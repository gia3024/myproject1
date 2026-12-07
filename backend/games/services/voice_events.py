import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from common.tenancy import channel_group_name, get_current_tenant

from common.services import (
    GAME_END_VOICE_TEXT,
    GAME_START_VOICE_TEXT,
    VoiceGenerationError,
    build_winner_prize_voice_key,
    build_winner_prize_voice_text,
    get_or_create_voice,
)

logger = logging.getLogger(__name__)

GAME_START_VOICE_KEY = "game_start"
GAME_END_VOICE_KEY = "game_end"


def _resolve_event_tenant(game_id, tenant=None, tenant_id=None):
    if tenant is not None:
        return tenant
    current = get_current_tenant()
    if current is not None and (tenant_id is None or current.pk == tenant_id):
        return current
    from common.models import Tenant
    from games.models import Game

    if tenant_id is not None:
        found = Tenant.objects.filter(pk=tenant_id, is_active=True).first()
        if found is not None:
            return found

    resolved_tenant_id = (
        Game.all_objects.filter(id=game_id).values_list("tenant_id", flat=True).first()
    )
    if resolved_tenant_id is not None:
        return Tenant.objects.filter(pk=resolved_tenant_id, is_active=True).first()
    return current


def broadcast_game_voice_event(
    *,
    game_id,
    event: str,
    voice_key: str,
    voice_text: str,
    tenant=None,
    tenant_id=None,
):
    safe_game_id = str(game_id)
    safe_event = str(event or "").strip()
    if not safe_game_id or not safe_event:
        return None

    resolved_tenant = _resolve_event_tenant(safe_game_id, tenant=tenant, tenant_id=tenant_id)
    resolved_tenant_id = getattr(resolved_tenant, "pk", None) or tenant_id

    try:
        audio_url = get_or_create_voice(voice_key, voice_text, tenant=resolved_tenant)
    except (VoiceGenerationError, ValueError) as exc:
        logger.warning(
            "Voice asset unavailable for event=%s game=%s key=%s: %s",
            safe_event,
            safe_game_id,
            voice_key,
            exc,
        )
        return None
    except Exception as exc:
        logger.exception(
            "Unexpected voice asset failure for event=%s game=%s key=%s: %s",
            safe_event,
            safe_game_id,
            voice_key,
            exc,
        )
        return None

    channel_layer = get_channel_layer()
    try:
        async_to_sync(channel_layer.group_send)(
            channel_group_name(f"game_{safe_game_id}", tenant_id=resolved_tenant_id),
            {
                "type": "voice_event",
                "event": safe_event,
                "audio_url": audio_url,
            },
        )
    except Exception as exc:
        logger.warning(
            "Group broadcast failed (voice_event) event=%s game=%s: %s",
            safe_event,
            safe_game_id,
            exc,
        )
        return None

    return audio_url


def broadcast_winner_prize_voice_event(
    *,
    game_id,
    prize_name: str = "",
    prize_type: str = "",
    tenant=None,
    tenant_id=None,
):
    return broadcast_game_voice_event(
        game_id=game_id,
        event="winner_prize",
        voice_key=build_winner_prize_voice_key(prize_name=prize_name, prize_type=prize_type),
        voice_text=build_winner_prize_voice_text(prize_name=prize_name, prize_type=prize_type),
        tenant=tenant,
        tenant_id=tenant_id,
    )
