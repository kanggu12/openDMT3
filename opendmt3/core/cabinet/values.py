"""The choices a player makes before the game starts, and the setting.ini lines each one writes.

Only values whose effect is known are offered. The game also reads multipleSample and fixed_frame, but where
those end up has not been traced yet, so they keep the game's own values (the setting step never touches them).

The client always draws a 1280x768 picture; the window size only stretches it. In full-screen mode the display
fix sizes the window to the whole monitor, so the window size matters only in window mode.
"""

import re

# Display modes: a borderless window over the whole monitor (the display fix stretches it), or a framed window.
DISPLAY_MODES = ("fullscreen", "window")

# Window sizes offered in window mode: the game's 1280x768 picture at 1, 1.25, 1.5, 1.75, 2, 2.5 and 3 times,
# all in its 5:3 shape. The launcher hides the ones larger than the monitor's work area.
WINDOW_SIZES = ("1280x768", "1600x960", "1920x1152", "2240x1344", "2560x1536", "3200x1920", "3840x2304")

# How the game's 60 frames a second are paced (openDMT3's in-game layer, native/cardreader). The game runs its logic
# once a frame, so it must stay at 60 (measured: its timers count frames; a faster rate runs the game faster): "game"
# is the client's own steps (17, 17 and 16 ms), "even" openDMT3's clock at exactly 60.0, each frame the same length,
# "music" that clock led by a song's music while one plays, so frame k of a song is shown at k/60 s of its music and
# the notes stay on the music after a stall (the layer's music lock).
FRAME_PACINGS = ("music", "even", "game")

# How the game's 1280x768 picture is enlarged to the window, openDMT3's in-game layer's own step (native/cardreader):
# "off" sharp bilinear (each game pixel a block of the same width), "smooth" bilinear (Direct3D's own stretch), "fsr1"
# AMD FidelityFX Super Resolution 1, "nis" NVIDIA Image Scaling, "anime4k" Anime4K's CNN x2 (a small neural network
# made for drawn art doubles the picture, then bilinear to the window). The names are the layer's (UPSCALE_NAMES in
# native/cardreader/postmath.c).
UPSCALES = ("off", "smooth", "fsr1", "nis", "anime4k")

# Where the game draws its picture (openDMT3's in-game layer, native/cardreader/render.c): "game" its own 1280x768,
# enlarged to the window by the upscale filter, or "display" at the picture's size on the screen (every target the game
# draws into made that large, every size it reads back answered as its own, its screen-space video turned to it), so
# its shapes, edges and moving art are drawn at the screen's own pixels and no upscale filter runs. The names are the
# layer's (OPENDMT3_RENDER in native/cardreader/logic.c).
RENDER_SIZES = ("game", "display")
RENDER_SIZE_DEFAULT = "game"

# The game's own pictures (its textures) while it draws at the screen's size: "original", or "2x" each enlarged twice on the
# player's graphics card as the game draws with it, by the network of the Anime4K filter (the in-game layer's,
# native/cardreader/textures.c). Read only while render_size is "display": at the game's own size a picture's texel is a
# pixel. The names are the layer's (TEXTURES_NAMES in native/cardreader/postmath.c).
TEXTURES = ("original", "2x")
TEXTURES_DEFAULT = "original"

# The upscale filters that sharpen, and so the ones the sharpness reads (the others ignore it).
SHARPENING_UPSCALES = ("fsr1", "nis")

# How much FSR 1 and NIS sharpen, from 0 (none) to 100 (the most).
SHARPNESS_RANGE = (0, 100)

# Smoothing of the game's jagged edges: FXAA or SMAA at its four presets over the finished picture, or supersampling,
# the game drawn with two or four pixels for each of the picture's and brought down to it. No multisampling: it changes
# no pixel of the game's static pictures (docs/architecture.md). The names are the layer's (AA_NAMES in
# native/cardreader/postmath.c).
ANTIALIASINGS = ("off", "fxaa", "smaa-low", "smaa-medium", "smaa-high", "smaa-ultra", "ssaa-2x", "ssaa-4x")
# The supersampled ones, with their pixels for each of the picture's. They draw at the screen's size and above, so
# render_size is "display" with them (normalize, changed).
SUPERSAMPLED = {"ssaa-2x": 2, "ssaa-4x": 4}

# What is beside a picture that keeps its shape: "dark" the launcher's darkest neutral, or "blur" the game's own picture
# enlarged to cover the screen, blurred, dark and slow to change (the in-game layer's, post.c). The names are the layer's
# (BARS_NAMES in native/cardreader/postmath.c).
BARS = ("dark", "blur")
BARS_DEFAULT = "dark"

# The finished picture's tone (the in-game layer's last pass, post.c): each from -50 to 50, 0 the game's own picture,
# and with all four at 0 nothing runs. The range is the layer's (TONE_MOST in native/cardreader/postmath.h).
TONES = ("brightness", "contrast", "saturation", "gamma")
TONE_RANGE = (-50, 50)

# The picture choices' defaults, kept in one place and equal to the layer's own (UPSCALE_DEFAULT, SHARPNESS_DEFAULT
# and AA_DEFAULT in native/cardreader/postmath.h), so a game started without the launcher looks the same.
UPSCALE_DEFAULT = "fsr1"
SHARPNESS_DEFAULT = 50
ANTIALIASING_DEFAULT = "off"

# The frame rate chip's corner while it is on, in the layer's order (CORNER_* in native/cardreader/logic.h). The bottom
# right is the default: there the chip is one line under the notes in the corner the game's FREE PLAY label held (the
# layer leaves that label out), where it covers none of the game's own labels or buttons on any of its screens
# (measured).
FPS_POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right")
FPS_POSITION_DEFAULT = "bottom_right"

# Motion clarity, the in-game layer's (native/cardreader/strobe.c): on a display whose refresh is a whole multiple of
# 60 Hz from 120 up, each 60 a second frame shown over its refreshes as a CRT lit it, so the eye's following of the
# moving notes smears less (up to 50 % at 120 Hz, 75 % at 240 Hz), the picture darker: "crt" a rolling beam from the top
# down, "bfi" black frames (every row lit from the frame's first refresh), "off" each frame shown whole (the default).
# The Screen page offers it only on such a display; the layer turns it off on any other.
MOTION_CLARITIES = ("off", "crt", "bfi")
MOTION_CLARITY_DEFAULT = "off"
# What an unreleased build saved for its Smooth line, now no choice (the judgement line follows a faster display by
# itself where a song cannot): read as off, so such a settings file reads as before.
MOTION_CLARITY_RETIRED = ("smooth", "smooth_line")

# The game's 1280x768 picture (5:3) in a window or screen of another shape: "keep" its shape, the largest such
# rectangle centred with bars of the launcher's darkest neutral on the other two sides (the default: at 16:9 a
# stretched picture is 6.7 % wider than drawn, at 21:9 43 %, at 5:4 25 % narrower), or "fill" the window. The pointer
# and a finger reach the game pixel under them either way (native/cardreader/logic.c pointer_for_game).
PICTURE_SHAPES = ("keep", "fill")
PICTURE_SHAPE_DEFAULT = "keep"

# The sound device: Windows' default output (followed when Windows changes it), or one output device by its
# DirectSound GUID, as the Sound page lists them (client/sound_devices.py).
DEFAULT_DEVICE = "default"
_GUID = re.compile(r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")

# Who mixes the game's sounds (the in-game layer's native/cardreader/openal.c): Windows' own DirectSound, as the game
# was made for (the default); or DSOAL's DirectSound over OpenAL Soft, which writes its mix to the device through
# WASAPI in shared mode ("openal"), or in exclusive mode, the device to itself while the game runs ("openal-exclusive").
# When OpenAL Soft cannot open the device, the game plays through Windows' DirectSound. The names are the layer's
# (SOUND_PATH_NAMES in native/cardreader/logic.c).
SOUND_PATHS = ("directsound", "openal", "openal-exclusive")
SOUND_PATH_DEFAULT = "directsound"

# The game's volume scale (setting.ini comment: "0 ~ 127").
VOLUME_MAX = 127

# How many milliseconds the game's frames are kept behind a song's music, for a sound device that plays late (Bluetooth
# and HDMI outputs, 100 to 300 ms): the in-game layer's music lock holds the frames, the notes and their judging that
# much later against the music (OPENDMT3_AUDIO_OFFSET, AUDIO_OFFSET_MAX in native/cardreader/logic.h). Never below 0:
# frames ahead of the game's own start would need more than one frame a refresh on a 60 Hz display.
AUDIO_OFFSET_RANGE = (0, 500)

# The player's sound in the file the launcher and the in-game layer both write (client/sound_file.py, sound.ini; the
# layer's native/cardreader/soundset.c, SOUND_NAMES in logic.c in this order): the master volume, the music's and the
# key sounds' (percent), and the equaliser's five bands by their middles (60 Hz low shelf, three peaks, 12 kHz high
# shelf), each a whole number of dB from -12 to 12.
EQ_BANDS = ("eq_60", "eq_250", "eq_1k", "eq_4k", "eq_12k")
EQ_RANGE = (-12, 12)
SOUND_FILE_VALUES = ("master_volume", "music_volume", "key_volume") + EQ_BANDS


def sound_range(name):
    """A sound value's range: a volume 0 to 100 percent, a band EQ_RANGE in dB."""
    return EQ_RANGE if name in EQ_BANDS else (0, 100)


# Every choice with its default. The defaults are the game's own values in its original setting.ini, except the
# mouse pointer, which a PC needs (the cabinet hid it under the touch screen).
DEFAULTS = {
    "display_mode": "fullscreen",   # borderless over the whole primary monitor
    "window_size": "1280x768",      # used in window mode only
    "vsync": True,                  # setting.ini vsync=true
    "glow": True,                   # setting.ini fullscene_glow=true
    "videos": True,                 # setting.ini UseVedio=true (the background videos behind the notes)
    "preload": False,               # setting.ini resource_preload=false and PreLoadMovie=false
    "cursor": True,                 # setting.ini show_cursor: shown for a mouse, hidden for a touch screen
    "master_volume": 100,           # percent of the whole mix (the layer's last stage: not a setting.ini line)
    "music_volume": 100,            # percent of bgm_volume 127, which the game applies to a song's music by its own curve
                                    # (measured: 40 log10(value / 127) dB); the layer moves it by that curve while it runs
    "key_volume": 100,              # the key sounds' volume, the layer's own (measured: the game never applies its
                                    # sfx_volume, still written from it); an older launcher's value starts at 100
    "eq_60": 0, "eq_250": 0, "eq_1k": 0, "eq_4k": 0, "eq_12k": 0,  # the equaliser's bands, flat (the layer's)
    "frame_pacing": "music",        # 60.0 a second by openDMT3's clock, led by a song's music (measured: the notes
                                    # stay within a frame of the music over a song; the client's own steps fall behind
                                    # it by about a quarter of a second a minute); not a setting.ini line
    "show_fps": False,              # the frame rate chip over the game (the layer's)
    "fps_position": FPS_POSITION_DEFAULT,  # its corner while it is on (the layer's; kept while it is off)
    "picture_shape": PICTURE_SHAPE_DEFAULT,  # the game's own shape kept with bars, or filling the window (the layer's)
    "textures": TEXTURES_DEFAULT,   # the game's own pictures enlarged twice (the layer's; kept while drawn at its own size)
    "bars": BARS_DEFAULT,           # what is in the bars beside a kept shape (the layer's; kept while it is filled)
    "render_size": RENDER_SIZE_DEFAULT,  # the game drawn at its own 1280x768, or at the screen's size (the layer's)
    "sound_device": DEFAULT_DEVICE, # Windows' default output (not a setting.ini line: the layer's)
    "low_latency": True,            # Windows' sound engine at the shortest period the game's output offers while the
                                    # game runs, 10 ms otherwise (the layer's: native/cardreader/engine.c)
    "sound_path": SOUND_PATH_DEFAULT,  # who mixes the game's sounds: Windows' DirectSound (the layer's)
    "audio_offset": 0,              # ms the frames are kept behind a song's music (the layer's music lock; none)
    "motion_clarity": MOTION_CLARITY_DEFAULT,  # each frame shown whole, or over its refreshes as a CRT (the layer's)
    "flip_model": False,            # Direct3D 9Ex's flip model for the borderless full screen, in place of the copy
                                    # (the layer's; an experiment, off by default)
    "upscale": UPSCALE_DEFAULT,     # how the picture is enlarged to the window (the layer's)
    "sharpness": SHARPNESS_DEFAULT, # how much fsr1 and nis sharpen (the layer's)
    "antialiasing": ANTIALIASING_DEFAULT,  # edge smoothing before the enlarging (the layer's)
    "brightness": 0,                # the finished picture's tone, 0 the game's own (the layer's)
    "contrast": 0,
    "saturation": 0,
    "gamma": 0,
    "pass_times": False,            # the picture's GPU time measured by pass, into the launcher's log when the game
                                    # closes (the layer's; Help, Save a report carries it)
}

# The choices openDMT3's in-game layer reads when the game starts, not lines of setting.ini.
LAYER_CHOICES = ("frame_pacing", "show_fps", "fps_position", "sound_device", "upscale", "sharpness", "antialiasing",
                 "picture_shape", "pass_times", "low_latency", "sound_path", "render_size", "audio_offset",
                 "motion_clarity", "flip_model", "bars", "textures", "master_volume") + TONES + EQ_BANDS


class ChoiceError(ValueError):
    """A choice that is not one the launcher offers, worded for the person who made it."""


def _bool(name, value):
    """A yes/no choice; accepts the forms a settings file or a command line gives."""
    # JSON and the launcher pass real booleans.
    if isinstance(value, bool):
        return value
    # A command line passes text.
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    raise ChoiceError("%s takes on or off, not %r" % (name, value))


def _named(name, value, offered):
    """One of a fixed list of names; case and spaces around do not matter (the layer reads any case too)."""
    text = str(value).strip().lower()
    if text not in offered:
        # The whole list is said, so the person sees what to type instead.
        raise ChoiceError("%s takes %s, not %r" % (name, " or ".join(offered), value))
    return text


def _percent(name, value):
    """A volume or a strength in percent, 0 to 100."""
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):  # OverflowError: a number JSON reads as infinite (1e999)
        raise ChoiceError("%s takes a number from 0 to 100, not %r" % (name, value)) from None
    # Out-of-range numbers are refused rather than clamped, so a typo never passes silently.
    if not 0 <= number <= 100:
        raise ChoiceError("%s takes a number from 0 to 100, not %r" % (name, value))
    return number


def _tone(name, value):
    """One of the picture's tone's four, a whole number within TONE_RANGE, refused rather than clamped."""
    low, high = TONE_RANGE
    words = "%s takes a number from %d to %d, not %r" % (name, low, high, value)
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ChoiceError(words) from None
    if not low <= number <= high:
        raise ChoiceError(words)
    return number


def _decibels(name, value, low, high):
    """A whole number of decibels within the range given, refused rather than clamped (as the percentages are)."""
    words = "%s takes a number of dB from %d to %d, not %r" % (name, low, high, value)
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ChoiceError(words) from None
    if not low <= number <= high:
        raise ChoiceError(words)
    return number


def _milliseconds(name, value, low, high):
    """A whole number of milliseconds within the range given."""
    words = "%s takes a number of milliseconds from %d to %d, not %r" % (name, low, high, value)
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ChoiceError(words) from None
    # Refused rather than clamped, as the percentages are: a typo never passes silently.
    if not low <= number <= high:
        raise ChoiceError(words)
    return number


def normalize(values):
    """Every choice, checked, with the defaults filled in for those not given.

    Unknown names are refused: a misspelt choice would otherwise be kept and never take effect.
    """
    # Start from the defaults so a partial set (an old settings file, one command-line change) is complete.
    out = dict(DEFAULTS)
    for name, value in (values or {}).items():
        if name not in DEFAULTS:
            raise ChoiceError("there is no setting called %r" % name)
        if name == "display_mode":
            if value not in DISPLAY_MODES:
                raise ChoiceError("display_mode takes %s, not %r" % (" or ".join(DISPLAY_MODES), value))
            out[name] = value
        elif name == "window_size":
            if value not in WINDOW_SIZES:
                raise ChoiceError("window_size takes one of %s, not %r" % (", ".join(WINDOW_SIZES), value))
            out[name] = value
        elif name == "frame_pacing":
            out[name] = _named(name, value, FRAME_PACINGS)
        elif name == "upscale":
            out[name] = _named(name, value, UPSCALES)
        elif name == "antialiasing":
            out[name] = _named(name, value, ANTIALIASINGS)
        elif name == "fps_position":
            out[name] = _named(name, value, FPS_POSITIONS)
        elif name == "picture_shape":
            out[name] = _named(name, value, PICTURE_SHAPES)
        elif name == "sound_path":
            out[name] = _named(name, value, SOUND_PATHS)
        elif name == "render_size":
            out[name] = _named(name, value, RENDER_SIZES)
        elif name == "motion_clarity":
            retired = str(value).strip().lower() in MOTION_CLARITY_RETIRED
            out[name] = MOTION_CLARITY_DEFAULT if retired else _named(name, value, MOTION_CLARITIES)
        elif name == "sound_device":
            text = str(value).strip()
            if text.lower() == DEFAULT_DEVICE:
                out[name] = DEFAULT_DEVICE
            elif _GUID.fullmatch(text):
                # GUIDs are kept in upper case, as Windows writes them, so one device is always one text.
                out[name] = text.upper()
            else:
                raise ChoiceError("sound_device takes default or a device's GUID ({xxxxxxxx-xxxx-xxxx-xxxx-"
                                  "xxxxxxxxxxxx}, as --sound-devices lists them), not %r" % value)
        elif name in ("master_volume", "music_volume", "key_volume", "sharpness"):
            out[name] = _percent(name, value)
        elif name == "bars":
            out[name] = _named(name, value, BARS)
        elif name == "textures":
            out[name] = _named(name, value, TEXTURES)
        elif name in TONES:
            out[name] = _tone(name, value)
        elif name in EQ_BANDS:
            out[name] = _decibels(name, value, *EQ_RANGE)
        elif name == "audio_offset":
            out[name] = _milliseconds(name, value, *AUDIO_OFFSET_RANGE)
        else:
            # The rest are on/off choices.
            out[name] = _bool(name, value)
    # Supersampling draws at the screen's size and above (the layer does the same on its own).
    if out["antialiasing"] in SUPERSAMPLED:
        out["render_size"] = "display"
    return out


def readable(values):
    """(The choices of a settings file that can be taken, checked with the defaults filled in; {name: why not} for the
    rest): a value edited by hand or one a newer openDMT3 wrote takes none of the others with it."""
    kept, refused = {}, {}
    for name, value in (values or {}).items():
        try:
            normalize({name: value})
        except ChoiceError as e:
            refused[name] = str(e)
        else:
            kept[name] = value
    return normalize(kept), refused


def changed(values, name, value):
    """The choices with one of them changed, checked, and any that cannot stand beside the new one moved to what can:
    supersampling turns drawing at the screen's size on (normalize), and the game drawn at its own size again turns
    supersampling off. The last change is the one kept, in the window and from the command line alike."""
    out = dict(values)
    out[name] = value
    if name == "render_size" and out.get("antialiasing") in SUPERSAMPLED and str(value).strip().lower() == "game":
        out["antialiasing"] = "off"
    return normalize(out)


def to_game_volume(percent):
    """Percent (0 to 100) on the game's 0 to 127 scale, rounded to the nearest step; never 0: the game sets a song's
    music from bgm_volume by its own curve (measured: 40 log10(value / 127) dB; it never applies sfx_volume), and the
    in-game layer moves it from there by that curve when the player changes the volume while the game runs (a game
    started at 0 would have nothing to move), so 0 % is the layer's own silence (logic.c volume_moved)."""
    return max(1, int(round(percent * VOLUME_MAX / 100.0)))


def ini_changes(values):
    """The setting.ini lines the choices write, as {key: text}.

    The setting step adds the lines every PC needs (no exclusive full screen, the data folder paths) on top.
    """
    v = normalize(values)
    # Window mode keeps the frame; full-screen mode is a borderless window the display fix stretches.
    borderless = v["display_mode"] == "fullscreen"
    # The window size is written only for window mode; full screen keeps the game's 1280x768, which the fix
    # replaces with the monitor's size when the window opens.
    width, height = (v["window_size"] if not borderless else "1280x768").split("x")
    # setting.ini spells booleans in lower case.
    flag = lambda b: "true" if b else "false"
    return {
        "popup_style": flag(borderless),
        "screen_width": width,
        "screen_height": height,
        "vsync": flag(v["vsync"]),
        "fullscene_glow": flag(v["glow"]),
        "UseVedio": flag(v["videos"]),
        "resource_preload": flag(v["preload"]),
        "PreLoadMovie": flag(v["preload"]),
        "show_cursor": flag(v["cursor"]),
        "bgm_volume": str(to_game_volume(v["music_volume"])),
        "sfx_volume": str(to_game_volume(v["key_volume"])),
    }


def layer_environment(values, language="en"):
    """What openDMT3's in-game layer (CRT_R1.dll, native/cardreader) reads from its environment when the game starts:
    the words' language, whether it draws its own pointer, the frame pacing, the frame rate chip and its corner, the
    sound device, who mixes the game's sounds and whether the sound engine's shortest period is asked for, the upscale
    filter with its sharpness, the anti-aliasing, the picture's tone, its shape with what is in the bars, whether the
    picture's GPU time is measured by pass, the size the game draws at and whether its own pictures are enlarged for it,
    the audio offset, motion clarity, the flip model. PLAY starts the game with these on top of the launcher's own
    environment."""
    v = normalize(values)
    return {
        # The menu's and the question's words follow the launcher's language.
        "OPENDMT3_LANGUAGE": "ko" if language == "ko" else "en",
        # A touch screen hides the pointer (show_cursor in setting.ini): the layer then leaves it to the game.
        "OPENDMT3_CURSOR": "on" if v["cursor"] else "off",
        # The client's own 60 a second, or openDMT3's even clock at the same rate.
        "OPENDMT3_PACING": v["frame_pacing"],
        # The frame rate chip over the game, and its corner.
        "OPENDMT3_FPS": "on" if v["show_fps"] else "off",
        "OPENDMT3_FPS_POSITION": v["fps_position"],
        # Empty: Windows' default output, as the game opens it by itself.
        "OPENDMT3_SOUND_DEVICE": "" if v["sound_device"] == DEFAULT_DEVICE else v["sound_device"],
        # The sound engine's shortest period on that device while the game runs, or Windows' own.
        "OPENDMT3_LOW_LATENCY": "on" if v["low_latency"] else "off",
        # Who mixes the game's sounds, by the layer's names for it.
        "OPENDMT3_SOUND_PATH": v["sound_path"],
        # How the picture is enlarged to the window, by the layer's names for it.
        "OPENDMT3_UPSCALE": v["upscale"],
        # FSR 1's and NIS's sharpening as decimal text; always passed, so the layer never falls back to its own.
        "OPENDMT3_SHARPNESS": str(v["sharpness"]),
        # Edge smoothing before the enlarging, by the layer's names for it.
        "OPENDMT3_ANTIALIASING": v["antialiasing"],
        # The finished picture's tone, each as decimal text.
        "OPENDMT3_BRIGHTNESS": str(v["brightness"]),
        "OPENDMT3_CONTRAST": str(v["contrast"]),
        "OPENDMT3_SATURATION": str(v["saturation"]),
        "OPENDMT3_GAMMA": str(v["gamma"]),
        # The game's own shape kept with bars beside it, or the window filled.
        "OPENDMT3_PICTURE_SHAPE": v["picture_shape"],
        # The bars beside it dark, or with the game's picture blurred.
        "OPENDMT3_BARS": v["bars"],
        # The game's own pictures as they are, or enlarged twice while it draws at the screen's size.
        "OPENDMT3_TEXTURES": v["textures"],
        # The picture's GPU time by pass: the layer's note beside it, read into the launcher's log at the game's end.
        "OPENDMT3_PASS_TIMES": "on" if v["pass_times"] else "off",
        # The game drawn at its own 1280x768 or at the screen's size.
        "OPENDMT3_RENDER": v["render_size"],
        # The frames kept this many milliseconds behind a song's music (whole milliseconds as decimal text; 0: none).
        "OPENDMT3_AUDIO_OFFSET": str(v["audio_offset"]),
        # The player's sound values as the game starts with them (setting.ini has the same music and key sounds'), in
        # the sound file's names, one "name=value" each, ";" between.
        "OPENDMT3_SOUND_VALUES": ";".join("%s=%d" % (n, v[n]) for n in SOUND_FILE_VALUES),
        # Each frame shown whole, or over its refreshes as a CRT's beam or black frames, by the layer's names.
        "OPENDMT3_MOTION_CLARITY": v["motion_clarity"],
        # The borderless full screen's frames handed to Windows' compositor (flipped) instead of copied into it.
        "OPENDMT3_FLIP_MODEL": "on" if v["flip_model"] else "off",
    }
