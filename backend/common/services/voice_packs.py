"""Canonical voice-pack definitions and pre-generation helpers.

Voice packs are generated once (for example during deployment), stored as
content-addressed files under ``MEDIA_ROOT/voice_assets`` and served with
immutable cache headers.  The browser therefore downloads each clip once and
never has to wait for ElevenLabs while a game is running.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

from common.models import VoiceAsset

from .voice_assets import (
    VoiceGenerationError,
    build_voice_text_hash,
    delete_voice_asset,
    get_existing_voice_urls,
    get_or_create_voice,
    normalize_voice_text,
    resolve_voice_tenant,
)

PACK_REVISION_ENV = "VOICE_PACK_REVISION"
DEFAULT_PACK_MODEL_ID = "eleven_multilingual_v2"
DEFAULT_PACK_REVISION = "1"

# ElevenLabs public voice ids.  Every pack can be overridden independently
# through ELEVEN_VOICE_ID_<PACK_KEY> (for example ELEVEN_VOICE_ID_FUNNY).
VOICE_PACK_DEFINITIONS: dict[str, dict] = {
    "classic": {
        "label": "Classic",
        "voice_id": "EXAVITQu4vr4xnSDxMaL",
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.80,
            "style": 0.15,
            "use_speaker_boost": True,
        },
    },
    "female_shout": {
        "label": "Female Shout",
        "voice_id": "21m00Tcm4TlvDq8ikWAM",
        "voice_settings": {
            "stability": 0.30,
            "similarity_boost": 0.85,
            "style": 0.55,
            "use_speaker_boost": True,
        },
    },
    "funny": {
        "label": "Funny",
        "voice_id": "TxGEqnHWrfWFTfGW9XjX",
        "voice_settings": {
            "stability": 0.35,
            "similarity_boost": 0.75,
            "style": 0.60,
            "use_speaker_boost": True,
        },
    },
    "crazy": {
        "label": "Crazy",
        "voice_id": "pNInz6obpgDQGcFmaJgB",
        "voice_settings": {
            "stability": 0.25,
            "similarity_boost": 0.70,
            "style": 0.70,
            "use_speaker_boost": True,
        },
    },
    "male_deep": {
        "label": "Male Deep",
        "voice_id": "onwK4e9ZLuTAKqWW03F9",
        "voice_settings": {
            "stability": 0.55,
            "similarity_boost": 0.85,
            "style": 0.20,
            "use_speaker_boost": True,
        },
    },
    "male_energetic": {
        "label": "Male Energetic",
        "voice_id": "TX3LPaxmHKxFdv7VOQHJ",
        "voice_settings": {
            "stability": 0.30,
            "similarity_boost": 0.80,
            "style": 0.55,
            "use_speaker_boost": True,
        },
    },
    "royal_commander": {
        "label": "Royal Commander",
        "voice_id": "SOYHLrjzK2X1ezoPC6cr",
        "voice_settings": {
            "stability": 0.60,
            "similarity_boost": 0.90,
            "style": 0.25,
            "use_speaker_boost": True,
        },
    },
    "sports_commentator": {
        "label": "Sports Commentator",
        "voice_id": "IKne3meq5aSn9XLyUdCD",
        "voice_settings": {
            "stability": 0.30,
            "similarity_boost": 0.80,
            "style": 0.60,
            "use_speaker_boost": True,
        },
    },
    "funny_cartoon": {
        "label": "Funny Cartoon",
        "voice_id": "FGY2WhTYpPnrIDTdsKH5",
        "voice_settings": {
            "stability": 0.30,
            "similarity_boost": 0.70,
            "style": 0.65,
            "use_speaker_boost": True,
        },
    },
    "funny_comedic": {
        "label": "Funny Comedic",
        "voice_id": "AZnzlk1XvdvUeBnXmlld",
        "voice_settings": {
            "stability": 0.30,
            "similarity_boost": 0.75,
            "style": 0.65,
            "use_speaker_boost": True,
        },
    },
}

# Keep these texts byte-for-byte aligned with frontend/src/utils/bingoCalls.ts.
BINGO_SPECIAL_CALLS: dict[int, str] = {
    1: "Kelly's eye",
    2: "One little duck",
    3: "Cup of tea",
    5: "Man alive",
    6: "Tom mix",
    7: "Lucky seven",
    8: "Garden gate",
    9: "Doctors orders",
    10: "Boris den",
    11: "Legs eleven",
    12: "One dozen",
    13: "Unlucky for some",
    15: "Young and keen",
    16: "Sweet sixteen",
    17: "Dancing queen",
    18: "Coming of age",
    19: "Goodbye teens",
    20: "One score",
    21: "Key of the door",
    22: "Two little ducks",
    23: "Thee and me",
    24: "Two dozen",
    25: "Duck and dive",
    26: "Pick and mix",
    27: "Gateway to heaven",
    28: "In a state",
    30: "Dirty gerty",
    31: "Get up and run",
    32: "Buckle my shoe",
    33: "Dirty knee",
    34: "Ask for more",
    35: "Jump and jive",
    36: "Three dozen",
    37: "More than eleven",
    38: "Christmas cake",
    39: "Steps",
    40: "Life begins",
    41: "Time for fun",
    42: "Winnie the pooh",
    43: "Down on your knee",
    44: "Droopy drawers",
    45: "Half way there",
    46: "Up to tricks",
    47: "Four and seven",
    48: "Four dozen",
    49: "Rise and shine",
    50: "Half a century",
    51: "Tweak of the thumb",
    52: "Danny la rue",
    53: "Stuck in the tree",
    54: "Clean the floor",
    55: "Snakes alive",
    56: "Was she worth it",
    57: "Heinz varieties",
    58: "Make them wait",
    59: "Brighton line",
    60: "Five dozen",
    61: "Bakers bun",
    62: "Turn the screw",
    63: "Tickle me",
    64: "Red raw",
    65: "Old age pension",
    66: "Clickety click",
    67: "Made in heaven",
    68: "Saving grace",
    69: "Either way up",
    70: "Three score and ten",
    71: "Bang on the drum",
    72: "Six dozen",
    73: "Queen bee",
    74: "Hit the floor",
    75: "Strive and strive",
    76: "Trombones",
    77: "Sunset strip",
    78: "Heaven gate",
    79: "One more time",
    80: "Gandhi ate nothing",
    81: "Stop and run",
    82: "Straight on through",
    83: "Time for tea",
    84: "Seven dozen",
    85: "Staying alive",
    86: "Between the sticks",
    87: "Torquay in Devon",
    88: "Two fat ladies",
    89: "Nearly there",
    90: "Top of the house",
}

FUNNY_OPENERS = (
    "Eyes down, sparkle up",
    "Bingo drums rolling",
    "Hold your dabbers",
    "Big win vibration",
    "Tambola thunder time",
)

FUNNY_CLOSERS = (
    "Mark it if you got it",
    "No cheating, only dabbing",
    "Smile and check your ticket",
    "Lucky vibes only",
    "Ticket pe tick lagao",
)

GAME_START_VOICE_TEXT = (
    "The game is about to start. Players get ready. Today is your lucky day."
)
GAME_END_VOICE_TEXT = "The game has ended. Congratulations to all winners."

WINNER_PRIZE_TYPES = (
    "FIRST_HOUSE",
    "SECOND_HOUSE",
    "THIRD_HOUSE",
    "FULL_SHEET",
    "HALF_SHEET",
    "TOP_LINE",
    "MIDDLE_LINE",
    "BOTTOM_LINE",
    "BOX",
    "CORNER",
    "STAR",
    "EARLY_5",
    "QUICK_6",
    "QUICK_7",
)

_PRIZE_LABEL_OVERRIDES = {
    "HALF_SHEET": "Half Sheet Bonus",
    "FULL_SHEET": "Full Sheet Bonus",
}

_PRIZE_LABELS = {
    "FIRST_HOUSE": "First Full House",
    "SECOND_HOUSE": "Second Full House",
    "THIRD_HOUSE": "Third Full House",
    "FULL_SHEET": "Full Sheet Bonus",
    "HALF_SHEET": "Half Sheet Bonus",
    "TOP_LINE": "Top Line",
    "MIDDLE_LINE": "Middle Line",
    "BOTTOM_LINE": "Bottom Line",
    "BOX": "Box Bonus",
    "CORNER": "Corner",
    "STAR": "Star",
    "EARLY_5": "Early 5",
    "QUICK_6": "Quick 6",
    "QUICK_7": "Quick 7",
}


@dataclass(frozen=True)
class VoicePackConfig:
    key: str
    label: str
    voice_id: str
    model_id: str
    voice_settings: dict
    hash_salt: str
    tenant_id: int | None = None
    api_key: str = field(default="", repr=False)


def normalize_voice_pack_key(value: str) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def available_voice_pack_keys() -> tuple[str, ...]:
    return tuple(VOICE_PACK_DEFINITIONS.keys())


def resolve_voice_pack(pack_key: str, tenant=None, *, shared: bool = False) -> VoicePackConfig:
    normalized = normalize_voice_pack_key(pack_key)
    definition = VOICE_PACK_DEFINITIONS.get(normalized)
    if definition is None:
        raise ValueError(f"Unknown voice pack: {pack_key}")

    resolved_tenant = None if shared else resolve_voice_tenant(tenant)
    tenant_voice = resolved_tenant.get_voice_override(normalized) if resolved_tenant is not None else ""
    voice_id = tenant_voice or str(os.getenv(f"ELEVEN_VOICE_ID_{normalized.upper()}", "")).strip()
    if not voice_id:
        voice_id = str(definition["voice_id"])

    model_id = (
        str(getattr(resolved_tenant, "elevenlabs_pack_model_id", "") or "").strip()
        if resolved_tenant is not None
        else ""
    )
    if not model_id:
        model_id = str(os.getenv(f"ELEVEN_MODEL_ID_{normalized.upper()}", "")).strip()
    if not model_id:
        model_id = str(os.getenv("ELEVEN_PACK_MODEL_ID", DEFAULT_PACK_MODEL_ID)).strip()
    if not model_id:
        model_id = DEFAULT_PACK_MODEL_ID

    voice_settings = dict(definition.get("voice_settings") or {})
    tenant_revision = getattr(resolved_tenant, "voice_pack_revision", None) if resolved_tenant is not None else None
    if tenant_revision:
        revision = str(tenant_revision)
    else:
        revision = str(os.getenv(PACK_REVISION_ENV, DEFAULT_PACK_REVISION)).strip() or DEFAULT_PACK_REVISION
    settings_json = json.dumps(voice_settings, sort_keys=True, separators=(",", ":"))
    scope_part = "shared=1" if shared else f"tenant={resolved_tenant.pk}"
    hash_salt = (
        f"{scope_part}|voice_pack={normalized}|voice_id={voice_id}|"
        f"model_id={model_id}|settings={settings_json}|revision={revision}"
    )

    api_key = (
        str(os.getenv("ELEVEN_API_KEY", "")).strip()
        if shared
        else resolved_tenant.get_elevenlabs_api_key()
    )

    return VoicePackConfig(
        key=normalized,
        label=str(definition.get("label") or normalized.replace("_", " ").title()),
        voice_id=voice_id,
        model_id=model_id,
        voice_settings=voice_settings,
        hash_salt=hash_salt,
        tenant_id=None if shared else resolved_tenant.pk,
        api_key=api_key,
    )


def normalize_prize_token(value: str) -> str:
    token = str(value or "").strip().upper().replace(" ", "_").replace("-", "_")
    if token == "HALF_SHEET_BONUS":
        return "HALF_SHEET"
    if token == "FULL_SHEET_BONUS":
        return "FULL_SHEET"
    return token


def humanize_prize_label(prize_name: str = "", prize_type: str = "") -> str:
    direct_label = str(prize_name or "").strip()
    if direct_label:
        return direct_label

    normalized = normalize_prize_token(prize_type)
    if not normalized:
        return "Prize"
    return _PRIZE_LABELS.get(
        normalized,
        _PRIZE_LABEL_OVERRIDES.get(normalized, normalized.replace("_", " ").title()),
    )


def build_winner_prize_voice_text(prize_name: str = "", prize_type: str = "") -> str:
    prize_label = humanize_prize_label(prize_name=prize_name, prize_type=prize_type)
    return f"Congratulations players. {prize_label} prize has been won."


def _prize_key_fragment(prize_name: str = "", prize_type: str = "") -> str:
    normalized = normalize_prize_token(prize_type)
    if normalized:
        return normalized.lower()

    label = str(prize_name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if label:
        return "".join(ch for ch in label if ch.isalnum() or ch == "_").strip("_") or "generic"
    return "generic"


def build_winner_prize_voice_key(prize_name: str = "", prize_type: str = "") -> str:
    return f"winner_prize_{_prize_key_fragment(prize_name=prize_name, prize_type=prize_type)}"


def build_winner_pack_clip_key(prize_type: str = "") -> str:
    token = normalize_prize_token(prize_type)
    if token in WINNER_PRIZE_TYPES:
        return f"winner_{token}"
    return "winner_GENERIC"


def get_bingo_call_text(number: int) -> str:
    try:
        safe = int(number)
    except (TypeError, ValueError):
        return ""
    if safe < 1 or safe > 90:
        return ""
    fun_text = BINGO_SPECIAL_CALLS.get(safe)
    if not fun_text:
        return f"Number {safe}"
    return f"Number {safe}. {fun_text}!"


def _speech_core(text: str) -> str:
    """Remove display punctuation before composing a longer spoken sentence."""
    return str(text or "").rstrip(" .!?")


def get_funny_bingo_speech_text(number: int) -> str:
    base = get_bingo_call_text(number)
    if not base:
        return ""
    opener = FUNNY_OPENERS[(number * 7 + 3) % len(FUNNY_OPENERS)]
    closer = FUNNY_CLOSERS[(number * 11 + 5) % len(FUNNY_CLOSERS)]
    return f"{opener}. {_speech_core(base)}. {closer}."


def build_number_speech_text(pack_key: str, number: int) -> str:
    key = normalize_voice_pack_key(pack_key)
    base = get_bingo_call_text(number)
    if not base:
        return ""

    core = _speech_core(base)
    if key == "female_shout":
        return f"Attention players. {core}!"
    if key in ("funny", "funny_cartoon"):
        return get_funny_bingo_speech_text(number)
    if key == "crazy":
        return f"Boom boom bingo! {core}. Repeat! {core}!"
    if key == "male_energetic":
        return f"Let's go {core}. Keep dabbing."
    if key == "royal_commander":
        return f"Royal call. {core}. Mark your ticket with pride."
    if key == "sports_commentator":
        return f"Live update. {core}. Crowd is on the edge of their seats."
    if key in ("funny_comedic", "funny_crazy"):
        return f"Boom boom bingo. {core}. Repeat. {core}."
    return base


def build_voice_pack_clip_texts(
    pack_key: str,
    tenant=None,
    *,
    shared: bool = False,
) -> dict[str, str]:
    """Return every clip key and the exact text that must be spoken."""
    config = resolve_voice_pack(pack_key, tenant=tenant, shared=shared)
    clips: dict[str, str] = {}

    for number in range(1, 91):
        clips[f"number_{number}"] = build_number_speech_text(config.key, number)

    clips["game_start"] = GAME_START_VOICE_TEXT
    clips["game_end"] = GAME_END_VOICE_TEXT
    clips["winner_GENERIC"] = "Congratulations players. A prize has been won."
    for prize_type in WINNER_PRIZE_TYPES:
        clips[f"winner_{prize_type}"] = build_winner_prize_voice_text(prize_type=prize_type)

    return {key: text for key, text in clips.items() if normalize_voice_text(text)}


def build_voice_pack_asset_key(pack_key: str, clip_key: str) -> str:
    return f"pack_{normalize_voice_pack_key(pack_key)}_{clip_key}"


def _build_manifest_version(config: VoicePackConfig, clip_hashes: dict[str, str]) -> str:
    if clip_hashes:
        payload = json.dumps(clip_hashes, sort_keys=True, separators=(",", ":"))
    else:
        payload = config.hash_salt
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def get_voice_pack_manifest(pack_key: str, tenant=None, *, shared: bool = False) -> dict:
    if shared:
        config = resolve_voice_pack(pack_key, shared=True)
        texts = build_voice_pack_clip_texts(config.key, shared=True)
        urls = get_existing_voice_urls(texts, hash_salt=config.hash_salt, shared=True)
        shared_config = config
        shared_urls = urls
        tenant_has_override = False
    else:
        tenant = resolve_voice_tenant(tenant)
        config = resolve_voice_pack(pack_key, tenant=tenant)
        texts = build_voice_pack_clip_texts(config.key, tenant=tenant)
        urls = get_existing_voice_urls(texts, hash_salt=config.hash_salt, tenant=tenant)
        default_revision = (
            str(os.getenv(PACK_REVISION_ENV, DEFAULT_PACK_REVISION)).strip()
            or DEFAULT_PACK_REVISION
        )
        tenant_revision = str(getattr(tenant, "voice_pack_revision", "") or "").strip()
        tenant_has_override = bool(
            tenant.get_voice_override(config.key)
            or str(getattr(tenant, "elevenlabs_pack_model_id", "") or "").strip()
            or (tenant_revision and tenant_revision != default_revision)
        )
        if not tenant_has_override:
            shared_config = resolve_voice_pack(pack_key, shared=True)
            shared_urls = get_existing_voice_urls(
                texts, hash_salt=shared_config.hash_salt, shared=True
            )
        else:
            shared_config = None
            shared_urls = {}

    clips: dict[str, str] = {}
    hashes: dict[str, str] = {}
    missing: list[str] = []
    for clip_key, text in texts.items():
        url = urls.get(clip_key)
        if url:
            clips[clip_key] = url
            hashes[clip_key] = build_voice_text_hash(text, hash_salt=config.hash_salt)
        elif not tenant_has_override and shared_config is not None and clip_key in shared_urls:
            clips[clip_key] = shared_urls[clip_key]
            hashes[clip_key] = build_voice_text_hash(text, hash_salt=shared_config.hash_salt)
        else:
            missing.append(clip_key)

    version = _build_manifest_version(config, hashes)
    return {
        "pack": config.key,
        "label": config.label,
        "tenant": "shared" if shared else (getattr(tenant, "slug", None) or config.tenant_id),
        "version": version,
        "model_id": config.model_id,
        "clips": clips,
        "missing": missing,
        "total_clips": len(texts),
        "available_clips": len(clips),
        "ready": len(missing) == 0,
    }


def list_voice_pack_summaries(tenant=None) -> list[dict]:
    summaries = []
    for pack_key in available_voice_pack_keys():
        manifest = get_voice_pack_manifest(pack_key, tenant=tenant)
        summaries.append(
            {
                "pack": manifest["pack"],
                "label": manifest["label"],
                "version": manifest["version"],
                "ready": manifest["ready"],
                "total_clips": manifest["total_clips"],
                "available_clips": manifest["available_clips"],
            }
        )
    return summaries


def generate_voice_pack(
    pack_key: str,
    *,
    tenant=None,
    shared: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> dict:
    """Generate missing clips for one pack.

    ``force`` deletes the pack's cached assets first so a changed voice or
    ElevenLabs settings can be rolled out by bumping VOICE_PACK_REVISION.
    """
    config = resolve_voice_pack(pack_key, tenant=tenant, shared=shared)
    texts = build_voice_pack_clip_texts(config.key, tenant=tenant, shared=shared)
    generated = 0
    skipped = 0
    failed: list[dict[str, str]] = []

    if force and not dry_run:
        for clip_key in texts:
            delete_voice_asset(
                build_voice_pack_asset_key(config.key, clip_key),
                tenant=tenant,
                shared=shared,
            )

    for clip_key, text in texts.items():
        asset_key = build_voice_pack_asset_key(config.key, clip_key)
        if dry_run:
            skipped += 1
            continue

        try:
            get_or_create_voice(
                asset_key,
                text,
                hash_salt=config.hash_salt,
                voice_id=config.voice_id,
                model_id=config.model_id,
                voice_settings=config.voice_settings,
                api_key=config.api_key,
                tenant=tenant,
                shared=shared,
            )
            generated += 1
        except (VoiceGenerationError, ValueError, OSError) as exc:
            failed.append({"clip": clip_key, "error": str(exc)})

    return {
        "pack": config.key,
        "label": config.label,
        "generated": generated,
        "skipped": skipped,
        "failed": failed,
        "total": len(texts),
    }
