import logging
import os
import shutil
import tempfile
from mutagen import File as MutagenFile
from mutagen.aiff import AIFF
from mutagen.id3 import ID3, POPM, TXXX
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.wave import WAVE
from mutagen.asf import ASF, ASFDWordAttribute, ASFUnicodeAttribute

logger = logging.getLogger(__name__)

_PRIMARY_MP3_RATING_MAP = {1: 13, 2: 1, 3: 54, 4: 64, 5: 118, 6: 128, 7: 186, 8: 196, 9: 242, 10: 255}
_ALTERNATIVE_MP3_RATING_MAP = {2: 1, 4: 64, 6: 128, 8: 196, 10: 255}
_PICARD_MP3_RATING_MAP = {2: 51, 4: 102, 6: 153, 8: 204, 10: 255}
_WMA_RATING_WRITE_MAP = {1: 1, 2: 1, 3: 25, 4: 25, 5: 50, 6: 50, 7: 75, 8: 75, 9: 99, 10: 99}
_WMA_RATING_READ_MAP = {1: 2, 25: 4, 50: 6, 75: 8, 99: 10}
_KNOWN_PRIMARY_RATING_PLAYERS = ["MusicBee", "no@email"]
_RATING_EMAIL = "no@email"
# --- Like tags in MusicBee format ---
_LIKE_TAG = "LOVE RATING"
_LIKE_TAG_ASF = "musicbee/LOVE RATING"
_LIKE_TAG_MP4 = "----:com.apple.iTunes:LOVERATING"
_LIKE_VALUE_ON = "L"
_LIKE_VALUE_OFF = "0"

# --- Atomic save temp files (created in the target file's directory) ---
_ATOMIC_TMP_PREFIX = ".ha_sync_tmp_"

# --- BASE STRATEGY CLASS ---
class RatingHandler:
    _log_name = "Rating"

    def read_all(self, file_path: str, sync_ratings: bool, sync_likes: bool):
        try:
            audio = self._load(file_path)
            if not audio.tags:
                return None, 0

            rating = self._read_rating(audio, file_path) if sync_ratings else None
            starred = self._read_like(audio, file_path) if sync_likes else 0
            return rating, starred
        except Exception as e:
            logger.error(f"{self._log_name} read all err ({file_path}): {e}")
        return None, 0

    def write_tags(self, file_path: str, rating: int | None, starred: bool | None, atomic_save: bool) -> tuple:
        # Empty Mutagen FileType is falsy (DictMixin.__len__); only None means load failure.
        audio = self._load(file_path)
        if audio is None:
            return None, None
        # add_tags() creates the container-specific tag (needed for WAV/AIFF) and raises if tags already exist.
        if audio.tags is None:
            audio.add_tags()

        r_status = None
        s_status = None

        if rating is not None:
            try:
                self._write_rating(audio, rating)
            except Exception as e:
                logger.error(f"{self._log_name} rating write prep err ({file_path}): {e}")
                r_status = False
            else:
                r_status = True

        if starred is not None:
            try:
                self._write_like(audio, starred)
            except Exception as e:
                logger.error(f"{self._log_name} like write prep err ({file_path}): {e}")
                s_status = False
            else:
                s_status = True

        try:
            self._safe_save(audio, file_path, atomic_save)
        except Exception as e:
            logger.error(f"{self._log_name} write tags err ({file_path}): {e}")
            if r_status: r_status = False
            if s_status: s_status = False
            raise

        return r_status, s_status

    def _load(self, file_path: str): raise NotImplementedError
    def _read_rating(self, audio, file_path: str): raise NotImplementedError
    def _read_like(self, audio, file_path: str): raise NotImplementedError
    def _write_rating(self, audio, rating: int): raise NotImplementedError
    def _write_like(self, audio, starred: bool): raise NotImplementedError

    def _safe_save(self, audio, file_path: str, atomic_save: bool):
        if atomic_save:
            # --- ATOMIC MODE (Copy-Save-Replace) ---
            dir_name = os.path.dirname(file_path)
            # Clean temp files left by crashed runs.
            for name in os.listdir(dir_name):
                if name.startswith(_ATOMIC_TMP_PREFIX):
                    try:
                        os.remove(os.path.join(dir_name, name))
                        logger.info(f"Removed stale atomic-save temp: {name}")
                    except OSError:
                        pass  # Best-effort cleanup: transient errors (e.g. NFS) are retried on the next write.
            fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=_ATOMIC_TMP_PREFIX)
            try:
                os.close(fd)
                shutil.copy(file_path, tmp_path)
                audio.save(tmp_path)
    
                # Flush to disk before atomic replace (power-loss protection).
                with open(tmp_path, 'r+b') as f:
                    os.fsync(f.fileno())
    
                os.replace(tmp_path, file_path)
                try:
                    dir_fd = os.open(dir_name, os.O_RDONLY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except OSError:
                    logger.debug(f"Directory fsync unsupported on {dir_name}; rename durability is best-effort")
            except Exception:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                raise

        else:
            # --- STANDARD WRITE MODE (In-place) ---
            audio.save(file_path)
            
            # --- POWER OR CONNECTION LOSS PROTECTION ---
            with open(file_path, 'r+b') as f:
                os.fsync(f.fileno())

# --- POPM CONVERSIONS ---
def _popm_rating_to_internal(popm_rating, email):
    if popm_rating == 0: return None
    if email in _KNOWN_PRIMARY_RATING_PLAYERS:
        for internal_rating, popm_value in _PRIMARY_MP3_RATING_MAP.items():
            if popm_rating == popm_value: return internal_rating
    for map_to_try in [_ALTERNATIVE_MP3_RATING_MAP, _PICARD_MP3_RATING_MAP]:
        for internal_rating, popm_value in map_to_try.items():
            if popm_rating == popm_value: return internal_rating
    # <=100 uses the 0-100 scale (WAV/AIFF); above uses 0-255.
    if popm_rating <= 100:
        return max(1, min(10, round(popm_rating / 10)))
    return min(10, max(1, round((popm_rating / 255) * 9 + 1)))

def _internal_rating_to_popm(internal_rating):
    if internal_rating == 0: return 0
    return _PRIMARY_MP3_RATING_MAP[internal_rating]

# --- ID3 STRATEGIES (MP3, AIFF, WAV) ---
class ID3Handler(RatingHandler):
    _log_name = "ID3"

    def _read_rating(self, audio, file_path: str):
        popm_frames = audio.tags.getall("POPM")
        if not popm_frames:
            return None
        try:
            selected_popm = None
            for email in _KNOWN_PRIMARY_RATING_PLAYERS:
                selected_popm = next((f for f in popm_frames if f.email == email), None)
                if selected_popm:
                    break

            if not selected_popm:
                selected_popm = popm_frames[0]

            return _popm_rating_to_internal(selected_popm.rating, selected_popm.email)
        except Exception as e:
            logger.error(f"{self._log_name} rating parse err ({file_path}): {e} | Raw: {popm_frames}")
            return None

    def _read_like(self, audio, file_path: str):
        like_frames = audio.tags.getall(f"TXXX:{_LIKE_TAG}")
        if not like_frames:
            return 0
        try:
            val_raw = like_frames[0].text[0]
            return 1 if val_raw == _LIKE_VALUE_ON else 0
        except Exception as e:
            logger.error(f"{self._log_name} like parse err ({file_path}): {e} | Raw: {like_frames}")
            return 0

    def _write_rating(self, audio, rating: int):
        popm_rating = _internal_rating_to_popm(rating)
        popm_frames = audio.tags.getall("POPM")
        if popm_frames:
            # Update the rating in each existing frame; count is intentionally untouched.
            for frame in popm_frames:
                frame.rating = popm_rating
        else:
            audio.tags.add(POPM(email=_RATING_EMAIL, rating=popm_rating))

    def _write_like(self, audio, starred: bool):
        value = _LIKE_VALUE_ON if starred else _LIKE_VALUE_OFF
        audio.tags.add(TXXX(encoding=3, desc=_LIKE_TAG, text=value))

class MP3Handler(ID3Handler):
    def _load(self, file_path): return MP3(file_path, ID3=ID3)

class AIFFHandler(ID3Handler):
    def _load(self, file_path): return AIFF(file_path)

class WAVHandler(ID3Handler):
    def _load(self, file_path): return WAVE(file_path)

# --- XIPH STRATEGIES (FLAC, OGG, OPUS, APE, WavPack) ---
class XiphHandler(RatingHandler):
    _log_name = "Xiph"

    def _read_rating(self, audio, file_path: str):
        rating_raw = audio.get("RATING")
        if not rating_raw:
            return None
        try:
            # str() converts APETextValue (APE/WavPack); normalize locale decimal comma before float().
            raw_str = str(rating_raw[0] if isinstance(rating_raw, list) else rating_raw)
            xiph_rating = float(raw_str.replace(',', '.').strip())
            if xiph_rating > 0:
                # Below 10 = 0-5 scale; 10+ = 0-100 scale (MusicBee; 10 is 0.5 stars).
                return max(1, min(10, xiph_rating * 2 if xiph_rating < 10 else round(xiph_rating / 10)))
            return None
        except Exception as e:
            logger.error(f"{self._log_name} rating parse err ({file_path}): {e} | Raw: {rating_raw}")
            return None

    def _read_like(self, audio, file_path: str):
        like_raw = audio.get(_LIKE_TAG)
        if not like_raw:
            return 0
        try:
            return 1 if like_raw[0] == _LIKE_VALUE_ON else 0
        except Exception as e:
            logger.error(f"{self._log_name} like parse err ({file_path}): {e} | Raw: {like_raw}")
            return 0

    def _write_rating(self, audio, rating: int):
        if rating > 0:
            audio["RATING"] = str(max(10, min(100, rating * 10)))
        elif "RATING" in audio:
            del audio["RATING"]

    def _write_like(self, audio, starred: bool):
        audio[_LIKE_TAG] = _LIKE_VALUE_ON if starred else _LIKE_VALUE_OFF

    def _load(self, file_path): return MutagenFile(file_path)

# --- MP4 STRATEGIES (M4A / AAC) ---
class MP4Handler(RatingHandler):
    _log_name = "MP4"

    def _read_rating(self, audio, file_path: str):
        rating_raw = audio.tags.get("rate")
        if not rating_raw:
            return None
        try:
            m4a_rating = int(rating_raw[0] if isinstance(rating_raw, list) else rating_raw)
            if m4a_rating > 0:
                return max(1, min(10, round(m4a_rating / 10)))
            return None
        except Exception as e:
            logger.error(f"{self._log_name} rating parse err ({file_path}): {e} | Raw: {rating_raw}")
            return None

    def _read_like(self, audio, file_path: str):
        like_raw = audio.tags.get(_LIKE_TAG_MP4)
        if not like_raw:
            return 0
        try:
            return 1 if like_raw[0].decode('utf-8') == _LIKE_VALUE_ON else 0
        except Exception as e:
            logger.error(f"{self._log_name} like parse err ({file_path}): {e} | Raw: {like_raw}")
            return 0

    def _write_rating(self, audio, rating: int):
        if rating > 0:
            m4a_rating = str(max(10, min(100, rating * 10)))
            # Mutagen expects str, not bytes, for short atoms like "rate".
            audio["rate"] = [m4a_rating]
        elif "rate" in audio.tags:
            del audio.tags["rate"]

    def _write_like(self, audio, starred: bool):
        value = _LIKE_VALUE_ON if starred else _LIKE_VALUE_OFF
        audio[_LIKE_TAG_MP4] = [bytes(value, 'utf-8')]

    def _load(self, file_path): return MP4(file_path)

# --- WMA STRATEGIES (Windows Media Audio / ASF) ---
class ASFHandler(RatingHandler):
    _log_name = "ASF"

    def _read_rating(self, audio, file_path: str):
        rating_raw = audio.tags.get("WM/SharedUserRating")
        if not rating_raw:
            return None
        try:
            wma_rating = rating_raw[0].value
            if wma_rating > 0:
                return _WMA_RATING_READ_MAP.get(wma_rating)
            return None
        except Exception as e:
            logger.error(f"{self._log_name} rating parse err ({file_path}): {e} | Raw: {rating_raw}")
            return None

    def _read_like(self, audio, file_path: str):
        like_raw = audio.tags.get(_LIKE_TAG_ASF)
        if not like_raw:
            return 0
        try:
            return 1 if like_raw[0].value == _LIKE_VALUE_ON else 0
        except Exception as e:
            logger.error(f"{self._log_name} like parse err ({file_path}): {e} | Raw: {like_raw}")
            return 0

    def _write_rating(self, audio, rating: int):
        if rating > 0:
            wma_rating = _WMA_RATING_WRITE_MAP[rating]
            audio.tags["WM/SharedUserRating"] = ASFDWordAttribute(wma_rating)
        elif "WM/SharedUserRating" in audio.tags:
            del audio.tags["WM/SharedUserRating"]

    def _write_like(self, audio, starred: bool):
        value = _LIKE_VALUE_ON if starred else _LIKE_VALUE_OFF
        audio.tags[_LIKE_TAG_ASF] = ASFUnicodeAttribute(value)

    def _load(self, file_path): return ASF(file_path)

HANDLER_REGISTRY = {
    ".flac": XiphHandler(), ".ogg": XiphHandler(), ".opus": XiphHandler(), ".ape": XiphHandler(), ".wv": XiphHandler(),
    ".mp3": MP3Handler(), ".aif": AIFFHandler(), ".aiff": AIFFHandler(), ".wav": WAVHandler(),
    ".m4a": MP4Handler(),
    ".wma": ASFHandler(),
}

def get_handler(file_path: str) -> RatingHandler | None:
    ext = os.path.splitext(file_path)[1].lower()
    return HANDLER_REGISTRY.get(ext)

def is_supported_file(file_path: str) -> bool:
    return get_handler(file_path) is not None

def set_tags_to_file(file_path: str, rating: int | None, starred: bool | None, atomic_save: bool) -> tuple:
    handler = get_handler(file_path)
    if handler: 
        return handler.write_tags(file_path, rating, starred, atomic_save)
    return None, None

def get_all_ratings_from_file(file_path: str, sync_ratings: bool, sync_likes: bool):
    handler = get_handler(file_path)
    return handler.read_all(file_path, sync_ratings, sync_likes) if handler else (None, 0)
