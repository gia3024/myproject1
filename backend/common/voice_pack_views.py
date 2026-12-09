from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from common.services import (
    available_voice_pack_keys,
    get_voice_pack_manifest,
    list_voice_pack_summaries,
)


class VoicePackListView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response({"detail": "A tenant is required."}, status=400)

        payload = {
            "tenant": tenant.slug,
            "packs": list_voice_pack_summaries(tenant=tenant),
            "total": len(available_voice_pack_keys()),
        }
        response = Response(payload)
        response["Cache-Control"] = "private, max-age=60"
        response["Vary"] = str(getattr(settings, "TENANT_HEADER", "X-Tenant-Key"))
        return response


class VoicePackDetailView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, pack: str):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response({"detail": "A tenant is required."}, status=400)

        try:
            manifest = get_voice_pack_manifest(pack, tenant=tenant)
        except ValueError:
            return Response({"detail": "Unknown voice pack."}, status=404)

        etag = f'"{manifest["version"]}"'
        if request.META.get("HTTP_IF_NONE_MATCH") == etag:
            response = Response(status=304)
        else:
            response = Response(manifest)

        response["ETag"] = etag
        response["Cache-Control"] = "private, max-age=60"
        response["Vary"] = str(getattr(settings, "TENANT_HEADER", "X-Tenant-Key"))
        return response
