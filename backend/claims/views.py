from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotAuthenticated, PermissionDenied
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from games.models import Game

from .utils.evaluator import evaluate_claims_for_game
from .models import Winner, Prize
from .serializers import WinnerSerializer


class IsAdminRole(BasePermission):
    """
    Admin-only permission based on user role or staff/superuser flags.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            raise NotAuthenticated("Authentication credentials were not provided.")
        if getattr(user, "role", None) == "ADMIN":
            return True
        if bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)):
            return True
        raise PermissionDenied("You do not have permission to perform this action.")


class AdminEvaluateClaimsView(APIView):
    """
    Admin-only endpoint to evaluate claims for a game.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminRole]

    def post(self, request):
        game_id = request.data.get("game_id")
        if not game_id:
            return Response({"detail": "game_id is required."}, status=400)

        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        # Server-side evaluation only; no prize type accepted from frontend.
        newly_claimed = evaluate_claims_for_game(game)

        winners = (
            Winner.objects.filter(game=game, prize__in=newly_claimed)
            .select_related("prize", "ticket")
            .order_by("created_at", "id")
        )

        return Response(WinnerSerializer(winners, many=True).data)


class GameWinnersView(APIView):
    """
    Public endpoint to list winners (claimed prizes) for a game.
    """

    permission_classes = [AllowAny]

    def get(self, request, game_id):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        print("SUMMARY CALLED")
        print("Summary game id:", game.id)
        winners = (
            Winner.objects.filter(game=game)
            .select_related("prize", "ticket")
            .order_by("created_at", "id")
        )
        print("Winners count in summary:", winners.count())
        print("Winner IDs returned:", list(winners.values_list("id", flat=True)))

        return Response(WinnerSerializer(winners, many=True).data)


def _serialize_prize(prize):
    return {
        "prize_type": prize.prize_type,
        "amount": prize.amount,
        "enabled": prize.enabled,
        "claimed": prize.is_claimed,
    }


def _parse_amount(value, prize_type):
    try:
        amount = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid amount for {prize_type}") from exc

    if amount < 0:
        raise ValueError(f"Amount cannot be negative for {prize_type}")

    return amount


def _parse_enabled(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    raise ValueError("enabled must be a boolean value.")


class PrizeListUpdateView(APIView):
    authentication_classes = [SessionAuthentication]
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        if self.request.method == "PUT":
            return [IsAdminRole()]
        return [IsAdminRole()]

    def get(self, request, game_id):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        prizes = Prize.objects.filter(game=game).order_by("prize_type", "id")
        return Response([_serialize_prize(prize) for prize in prizes])

    def post(self, request, game_id):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        if game.status == Game.Status.RUNNING:
            return Response({"detail": "Cannot configure prizes while game is RUNNING."}, status=400)

        payload = request.data
        if isinstance(payload, dict):
            payload = [payload]
        if not isinstance(payload, list) or not payload:
            return Response({"detail": "Expected a non-empty list of prizes."}, status=400)

        valid_types = {choice[0] for choice in Prize.PrizeType.choices}
        created = []
        existing = []
        seen_types = set()

        for item in payload:
            if not isinstance(item, dict):
                return Response({"detail": "Each prize payload item must be an object."}, status=400)

            prize_type = str(item.get("prize_type", "")).strip().upper()
            if prize_type not in valid_types:
                return Response({"detail": f"Invalid prize_type: {prize_type}"}, status=400)

            if prize_type in seen_types:
                return Response({"detail": f"Duplicate prize_type in request: {prize_type}"}, status=400)
            seen_types.add(prize_type)

            try:
                amount = _parse_amount(item.get("amount", 0), prize_type)
                enabled = _parse_enabled(item.get("enabled"), default=False)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)

            prize, was_created = Prize.objects.get_or_create(
                game=game,
                prize_type=prize_type,
                defaults={
                    "amount": amount,
                    "enabled": enabled,
                },
            )
            if was_created:
                created.append(_serialize_prize(prize))
            else:
                existing.append(_serialize_prize(prize))

        return Response(
            {
                "detail": f"Created {len(created)} prize(s).",
                "created": created,
                "existing": existing,
            },
            status=201 if created else 200,
        )

    def put(self, request, game_id):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        if game.status == Game.Status.RUNNING:
            return Response({"detail": "Cannot update prizes while game is RUNNING."}, status=400)

        payload = request.data
        if not isinstance(payload, list):
            return Response({"detail": "Expected a list of prizes."}, status=400)

        valid_types = {choice[0] for choice in Prize.PrizeType.choices}
        updated = []

        for item in payload:
            prize_type = item.get("prize_type")
            if prize_type not in valid_types:
                return Response({"detail": f"Invalid prize_type: {prize_type}"}, status=400)

            try:
                amount = _parse_amount(item.get("amount"), prize_type)
                enabled = _parse_enabled(item.get("enabled"), default=False)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)

            prize, _ = Prize.objects.update_or_create(
                game=game,
                prize_type=prize_type,
                defaults={
                    "amount": amount,
                    "enabled": enabled,
                },
            )
            updated.append(_serialize_prize(prize))

        return Response(updated)


class PrizeTypeListView(APIView):
    """
    Admin-only endpoint to list all available prize types.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(
            [{"prize_type": choice[0], "label": choice[1]} for choice in Prize.PrizeType.choices]
        )


class PrizeDetailUpdateView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminRole]

    def patch(self, request, game_id, prize_type):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        if game.status == Game.Status.RUNNING:
            return Response({"detail": "Cannot update prizes while game is RUNNING."}, status=400)

        normalized_type = str(prize_type).strip().upper()
        valid_types = {choice[0] for choice in Prize.PrizeType.choices}
        if normalized_type not in valid_types:
            return Response({"detail": f"Invalid prize_type: {normalized_type}"}, status=400)

        prizes_qs = Prize.objects.filter(game=game, prize_type=normalized_type).order_by("id")
        prize = prizes_qs.first()
        if prize is None:
            return Response({"detail": "Prize not found for this game."}, status=404)

        update_fields = {}
        if "amount" in request.data:
            try:
                update_fields["amount"] = _parse_amount(request.data.get("amount"), normalized_type)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)

        if "enabled" in request.data:
            try:
                update_fields["enabled"] = _parse_enabled(request.data.get("enabled"), default=False)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)

        if not update_fields:
            return Response({"detail": "Provide at least one of: amount, enabled."}, status=400)

        prizes_qs.update(**update_fields)
        prize.refresh_from_db()
        return Response(_serialize_prize(prize))

    def delete(self, request, game_id, prize_type):
        try:
            game = Game.objects.get(id=game_id)
        except Game.DoesNotExist:
            return Response({"detail": "Game not found."}, status=404)

        if game.status == Game.Status.RUNNING:
            return Response({"detail": "Cannot update prizes while game is RUNNING."}, status=400)

        normalized_type = str(prize_type).strip().upper()
        valid_types = {choice[0] for choice in Prize.PrizeType.choices}
        if normalized_type not in valid_types:
            return Response({"detail": f"Invalid prize_type: {normalized_type}"}, status=400)

        prizes_qs = Prize.objects.filter(game=game, prize_type=normalized_type)
        if not prizes_qs.exists():
            return Response({"detail": "Prize not found for this game."}, status=404)

        if prizes_qs.filter(is_claimed=True).exists():
            return Response({"detail": "Cannot remove a claimed prize."}, status=400)

        deleted_count, _ = prizes_qs.delete()
        return Response({"detail": "Prize removed.", "deleted": deleted_count})


class ClaimSubmitView(APIView):
    def post(self, request):
        # Manual claim submissions are disabled; claims are evaluated automatically.
        return Response(
            {"detail": "Manual claims are disabled. Claims are evaluated automatically."},
            status=400,
        )
