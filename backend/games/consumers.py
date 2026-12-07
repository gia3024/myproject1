import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

from common.tenancy import channel_group_name, tenant_context

VOICE_MODE_VALUES = {
    "CLASSIC",
    "FEMALE_SHOUT",
    "FUNNY",
    "CRAZY",
    "MALE_DEEP",
    "MALE_ENERGETIC",
    "ROYAL_COMMANDER",
    "SPORTS_COMMENTATOR",
    "FUNNY_CARTOON",
    "FUNNY_COMEDIC",
    "FUNNY_CRAZY",
}

VOICE_SPEED_MIN = 0.8
VOICE_SPEED_MAX = 1.5
VOICE_SPEED_DEFAULT = 1.0


class GameConsumer(AsyncWebsocketConsumer):
    @staticmethod
    def _game_belongs_to_tenant(tenant, game_id):
        from games.models import Game

        with tenant_context(tenant):
            return Game.objects.filter(id=game_id).exists()

    async def connect(self):
        self.tenant = self.scope.get("tenant")
        if self.tenant is None:
            await self.close(code=4404)
            return

        self.tenant_id = self.tenant.pk
        self.game_id = str(self.scope["url_route"]["kwargs"]["game_id"])

        # Never let a socket subscribe to another tenant's game.
        exists = await database_sync_to_async(self._game_belongs_to_tenant)(
            self.tenant, self.game_id
        )
        if not exists:
            await self.close(code=4404)
            return

        user = self.scope.get("user")
        if (
            user
            and getattr(user, "is_authenticated", False)
            and not getattr(user, "is_superuser", False)
            and getattr(user, "tenant_id", None) is not None
            and str(user.tenant_id) != str(self.tenant_id)
        ):
            await self.close(code=4403)
            return

        self.group_name = channel_group_name(
            f"game_{self.game_id}", tenant_id=self.tenant_id
        )
        self.global_group_name = channel_group_name(
            "global_lobby", tenant_id=self.tenant_id
        )
        print("Consumer CONNECTED")
        print("Joining group:", self.global_group_name)
        print("Joining group:", self.group_name)
        await self.channel_layer.group_add(self.global_group_name, self.channel_name)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if getattr(self, "group_name", None):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if getattr(self, "global_group_name", None):
            await self.channel_layer.group_discard(self.global_group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return

        try:
            payload = json.loads(text_data)
        except Exception:
            return

        if not isinstance(payload, dict):
            return

        user = self.scope.get("user")
        is_admin = bool(
            user
            and getattr(user, "is_authenticated", False)
            and (
                getattr(user, "is_superuser", False)
                or getattr(user, "is_staff", False)
                or getattr(user, "role", None) == "ADMIN"
            )
        )
        if not is_admin:
            return

        message_type = str(payload.get("type", "")).strip().lower()
        if message_type == "voice_mode_update":
            voice_mode = str(payload.get("voice_mode", "")).strip().upper()
            if voice_mode not in VOICE_MODE_VALUES:
                return

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "voice_mode_update",
                    "voice_mode": voice_mode,
                },
            )
            return

        if message_type == "voice_speed_update":
            try:
                voice_speed = float(payload.get("voice_speed", VOICE_SPEED_DEFAULT))
            except (TypeError, ValueError):
                return

            if not (VOICE_SPEED_MIN <= voice_speed <= VOICE_SPEED_MAX):
                return

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "voice_speed_update",
                    "voice_speed": round(voice_speed, 2),
                },
            )
            return

        return

    async def number_called(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "number.called",
                    "number": event["number"],
                    "called_numbers": event["called_numbers"],
                }
            )
        )

    async def game_started(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "game.started",
                    "message": event.get("message"),
                    "calling_interval": event.get("calling_interval"),
                }
            )
        )

    async def winner_announced(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "winner.announced",
                    "winner": event.get("winner"),
                }
            )
        )

    async def winner_broadcast(self, event):
        print("Consumer received winner event:", event)
        await self.send(
            text_data=json.dumps(
                {
                    "type": "winner",
                    "winner_id": event["winner_id"],
                    "ticket_id": event["ticket_id"],
                    "prize_id": event["prize_id"],
                    "prize_name": event["prize_name"],
                    "winner_name": event["winner_name"],
                    "timestamp": event["timestamp"],
                }
            )
        )

    async def game_finished(self, event):
        payload = {
            "type": "game.finished",
        }
        status = event.get("status")
        if isinstance(status, str) and status:
            payload["status"] = status
        await self.send(
            text_data=json.dumps(
                payload
            )
        )

    async def ticket_booked(self, event):
        print("Consumer received ticket_booked event:", event)
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "ticket_booked",
                    "data": payload,
                }
            )
        )

    async def booking_update(self, event):
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "booking_update",
                    "data": payload,
                }
            )
        )

    async def tickets_generated(self, event):
        print("Consumer received tickets_generated event:", event)
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "tickets_generated",
                    "data": payload,
                }
            )
        )

    async def new_game_created(self, event):
        print("Consumer received new_game_created event:", event)
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "new_game_created",
                    "game_id": event.get("game_id") or payload.get("id"),
                    "name": event.get("name") or payload.get("name"),
                    "active_theme": event.get("active_theme") or payload.get("active_theme"),
                    "data": payload,
                }
            )
        )

    async def game_update(self, event):
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "game_update",
                    "data": payload,
                }
            )
        )

    async def game_recreated(self, event):
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "game_recreated",
                    "data": payload,
                }
            )
        )

    async def leaderboard_update(self, event):
        payload = event.get("data", [])
        await self.send(
            text_data=json.dumps(
                {
                    "type": "LEADERBOARD_UPDATE",
                    "data": payload,
                }
            )
        )

    async def winner_announcement(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "WINNER_ANNOUNCEMENT",
                    "winner_name": event.get("winner_name", ""),
                    "prize_type": event.get("prize_type", ""),
                }
            )
        )

    async def voice_mode_update(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "VOICE_MODE_UPDATE",
                    "voice_mode": event.get("voice_mode", ""),
                }
            )
        )

    async def voice_speed_update(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "VOICE_SPEED_UPDATE",
                    "voice_speed": event.get("voice_speed", VOICE_SPEED_DEFAULT),
                }
            )
        )

    async def announcement_broadcast(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "announcement",
                    "message": event.get("message"),
                    "timestamp": event.get("timestamp"),
                    "game_id": event.get("game_id"),
                    "announcement_id": event.get("announcement_id"),
                    "audio_url": event.get("audio_url"),
                    "audio_mime_type": event.get("audio_mime_type"),
                }
            )
        )

    async def voice_event(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "voice_event",
                    "event": event.get("event"),
                    "audio_url": event.get("audio_url"),
                }
            )
        )


class LobbyConsumer(AsyncWebsocketConsumer):
    """Tenant-scoped global lobby channel for clients awaiting a new game."""

    async def connect(self):
        self.tenant = self.scope.get("tenant")
        if self.tenant is None:
            await self.close(code=4404)
            return

        self.tenant_id = self.tenant.pk
        user = self.scope.get("user")
        if (
            user
            and getattr(user, "is_authenticated", False)
            and not getattr(user, "is_superuser", False)
            and getattr(user, "tenant_id", None) is not None
            and str(user.tenant_id) != str(self.tenant_id)
        ):
            await self.close(code=4403)
            return

        self.global_group_name = channel_group_name(
            "global_lobby", tenant_id=self.tenant_id
        )
        await self.channel_layer.group_add(self.global_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if getattr(self, "global_group_name", None):
            await self.channel_layer.group_discard(self.global_group_name, self.channel_name)

    async def new_game_created(self, event):
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "new_game_created",
                    "game_id": event.get("game_id") or payload.get("id"),
                    "name": event.get("name") or payload.get("name"),
                    "active_theme": event.get("active_theme") or payload.get("active_theme"),
                    "data": payload,
                }
            )
        )

    async def game_recreated(self, event):
        payload = event.get("data", {})
        await self.send(
            text_data=json.dumps(
                {
                    "type": "game_recreated",
                    "data": payload,
                }
            )
        )
