"""The content API: Admin CRUD for sponsor tiers, sponsors, speakers and FAQ entries, the two image upload
routes, and the four anonymous public reads (SRS §13.5 to §13.7, §15.3; slice 4.2a plan §6).

Thin: the services hold the locks, the rules, the audit and the refusals (an `ApiError` carries its status).
Every Admin route needs `MANAGE_CONTENT` (Admin only, §2.4). The public views answer only through
`core.public_content.public_json` and `public_bytes` (a registry test enforces it). Operational notes are
comments, not docstrings: DRF publishes a view's docstring through OPTIONS, to anonymous callers on public
routes."""

from __future__ import annotations

from django.db.models import Count, Q
from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.public_content import PublicPagination, public_bytes, public_json
from apps.core.responses import ok
from apps.events import validation as v
from apps.events.serializers import required, split
from apps.festival.registry import ValueProblems

from . import images, public, serializers, services
from . import validation as cv
from .models import FaqEntry, Speaker, SpeakerKind, Sponsor, SponsorTier

ManageContent = requires(Capability.MANAGE_CONTENT, "Only an Admin may do this.")
MAX_VERSION_DIGITS = 10


def _bool_filter(request, name: str) -> bool | None:
    wanted = request.query_params.get(name)
    if wanted is None:
        return None
    if wanted not in ("true", "false"):
        raise v.field_error(name, "Use true or false.")
    return wanted == "true"


def _int_filter(request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if not raw.isascii() or not raw.isdigit() or int(raw) > v.MAX_STORABLE:
        raise v.field_error(name, "Must be a whole number.")
    return int(raw)


def _paginate(request, view, queryset, build):
    with read_snapshot():  # the count, the page and its related rows from one committed state
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(queryset, request, view=view)
        return paginator.get_paginated_response(build(list(page)))


# --- the generic Admin resource views -------------------------------------------------------------


class _ResourceListView(APIView):
    permission_classes = [IsAuthenticated, ManageContent]
    resource: services.Resource
    key: str

    def queryset(self, request):
        raise NotImplementedError

    def payloads(self, rows):
        raise NotImplementedError

    def body_of(self, pk: int):
        raise NotImplementedError

    def get(self, request):
        return _paginate(request, self, self.queryset(request), self.payloads)

    def post(self, request):
        control, fields = split(request.data, {"reason"})
        row = services.create(
            self.resource,
            fields,
            actor=request.user,
            reason=control.get("reason", ""),
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = self.body_of(row.pk)
        return ok({self.key: body}, status=status.HTTP_201_CREATED)


class _ResourceDetailView(APIView):
    permission_classes = [IsAuthenticated, ManageContent]
    resource: services.Resource
    key: str

    def body_of(self, pk: int):
        raise NotImplementedError

    def get(self, request, pk: int):
        with read_snapshot():
            body = self.body_of(pk)
        return ok({self.key: body})

    def patch(self, request, pk: int):
        control, fields = split(request.data, {"version", "reason"})
        required(control, "version")
        services.update(
            self.resource,
            pk,
            fields,
            version=control["version"],
            reason=control.get("reason", ""),
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = self.body_of(pk)
        return ok({self.key: body})

    def delete(self, request, pk: int):
        control, extra = split(request.data, {"version", "reason"})
        v.reject_unknown(extra, frozenset())
        required(control, "version")
        services.delete(
            self.resource,
            pk,
            version=control["version"],
            reason=control.get("reason", ""),
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        return ok()


def _found(model, pk: int, label: str):
    row = model.objects.filter(pk=pk).first()
    if row is None:
        raise v.not_found(f"There is no such {label}.")
    return row


# --- sponsor tiers --------------------------------------------------------------------------------


class SponsorTierListView(_ResourceListView):
    resource, key = services.TIER, "tier"

    def queryset(self, request):
        return SponsorTier.objects.order_by("display_order", "name", "id")

    def payloads(self, rows):
        counts = dict(
            SponsorTier.objects.filter(pk__in=[t.pk for t in rows])
            .annotate(n=Count("sponsors"))
            .values_list("pk", "n")
        )
        return [serializers.tier_payload(t, counts.get(t.pk, 0)) for t in rows]

    def body_of(self, pk: int):
        return self.payloads([_found(SponsorTier, pk, "sponsor tier")])[0]


class SponsorTierDetailView(_ResourceDetailView):
    resource, key = services.TIER, "tier"
    body_of = SponsorTierListView.body_of
    payloads = SponsorTierListView.payloads


# --- sponsors -------------------------------------------------------------------------------------


class SponsorListView(_ResourceListView):
    resource, key = services.SPONSOR, "sponsor"

    def queryset(self, request):
        rows = Sponsor.objects.all()
        tier, active = _int_filter(request, "tier"), _bool_filter(request, "active")
        if tier is not None:
            rows = rows.filter(tier_id=tier)
        if active is not None:
            rows = rows.filter(is_active=active)
        term = v.search_term(request.query_params.get("q"))
        if term:
            rows = rows.filter(name__icontains=term)
        return rows.order_by("display_order", "name", "id")

    def payloads(self, rows):
        return serializers.sponsors_payloads(rows)

    def body_of(self, pk: int):
        return self.payloads([_found(Sponsor, pk, "sponsor")])[0]


class SponsorDetailView(_ResourceDetailView):
    resource, key = services.SPONSOR, "sponsor"
    payloads = SponsorListView.payloads
    body_of = SponsorListView.body_of


# --- speakers -------------------------------------------------------------------------------------


class SpeakerListView(_ResourceListView):
    resource, key = services.SPEAKER, "speaker"

    def queryset(self, request):
        rows = Speaker.objects.all()
        kind = request.query_params.get("kind")
        if kind is not None:
            if kind not in SpeakerKind.values:
                raise v.field_error("kind", f"Must be one of: {', '.join(SpeakerKind.values)}.")
            rows = rows.filter(kind=kind)
        event, active = _int_filter(request, "event"), _bool_filter(request, "active")
        if event is not None:
            rows = rows.filter(event_id=event)
        if active is not None:
            rows = rows.filter(is_active=active)
        term = v.search_term(request.query_params.get("q"))
        if term:
            rows = rows.filter(Q(name__icontains=term) | Q(organisation__icontains=term))
        return rows.order_by("display_order", "name", "id")

    def payloads(self, rows):
        return serializers.speakers_payloads(rows)

    def body_of(self, pk: int):
        return self.payloads([_found(Speaker, pk, "speaker")])[0]


class SpeakerDetailView(_ResourceDetailView):
    resource, key = services.SPEAKER, "speaker"
    payloads = SpeakerListView.payloads
    body_of = SpeakerListView.body_of


# --- FAQ ------------------------------------------------------------------------------------------


class FaqListView(_ResourceListView):
    resource, key = services.FAQ, "entry"

    def queryset(self, request):
        rows = FaqEntry.objects.all()
        published = _bool_filter(request, "published")
        if published is not None:
            rows = rows.filter(is_published=published)
        category = cv.category_filter(request.query_params.get("category"))
        if category is not None:
            rows = rows.filter(category__iexact=category)
        term = v.search_term(request.query_params.get("q"))
        if term:
            rows = rows.filter(Q(question__icontains=term) | Q(answer__icontains=term))
        return rows.order_by("display_order", "id")

    def payloads(self, rows):
        return [serializers.faq_payload(e) for e in rows]

    def body_of(self, pk: int):
        return serializers.faq_payload(_found(FaqEntry, pk, "FAQ entry"))


class FaqDetailView(_ResourceDetailView):
    resource, key = services.FAQ, "entry"
    body_of = FaqListView.body_of


# --- image uploads (CS-5) -------------------------------------------------------------------------


def _upload_version(values: list[str]) -> int:
    """The multipart `version`: ASCII digits only, no sign and no spaces, sent once (review Low)."""
    if len(values) != 1:
        raise v.field_error(
            "version", "This field is required." if not values else "Send this field only once."
        )
    raw = values[0]
    if not raw.isascii() or not raw.isdigit() or len(raw) > MAX_VERSION_DIGITS:
        raise v.field_error("version", "Must be a whole number of 1 or more, in digits only.")
    return int(raw)


class _ImageView(APIView):
    # Both parsers are declared: the upload is multipart, the removal is JSON (review Low). Nothing else on
    # the Admin API reads multipart.
    permission_classes = [IsAuthenticated, ManageContent]
    parser_classes = [MultiPartParser, JSONParser]
    resource: services.Resource
    key: str

    def get_parsers(self):
        # Multipart is offered for PUT only (review B L-2): an anonymous POST body is never parsed as
        # multipart
        # before authentication. `self.request` is the Django request here, set by `View.setup`.
        if self.request.method == "PUT":
            return [MultiPartParser(), JSONParser()]
        return [JSONParser()]

    def body_of(self, pk: int):
        raise NotImplementedError

    def put(self, request, pk: int):
        field = self.resource.image[1]
        try:
            images.check_content_length(
                request.META.get("CONTENT_LENGTH")
            )  # before the parser reads the body
        except images.ImageRefused as refused:
            raise v.field_error(field, refused.message) from refused
        data = request.data
        if not hasattr(data, "getlist"):
            raise v.field_error(field, "Send the image as multipart form data.")
        files = request.FILES
        extra = sorted(set(data) - set(files) - {"version", "reason"})
        extra += sorted(set(files) - {field})
        if extra:
            raise v.invalid({name: v.NOT_ACCEPTED for name in extra})
        upload = files.get(field)
        if upload is None:
            raise v.field_error(field, "This field is required.")
        version = _upload_version(data.getlist("version"))
        reasons = data.getlist("reason")
        if len(reasons) > 1:
            raise v.field_error("reason", "Send this field only once.")
        if upload.size > images.MAX_BYTES:
            raise v.field_error(field, images.SIZE_MESSAGE)
        services.set_image(
            self.resource,
            pk,
            upload.read(),
            version=version,
            reason=reasons[0] if reasons else "",
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = self.body_of(pk)
        return ok({self.key: body})

    def delete(self, request, pk: int):
        control, extra = split(request.data, {"version", "reason"})
        v.reject_unknown(extra, frozenset())
        required(control, "version")
        services.remove_image(
            self.resource,
            pk,
            version=control["version"],
            reason=control.get("reason", ""),
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = self.body_of(pk)
        return ok({self.key: body})


class SponsorLogoView(_ImageView):
    resource, key = services.SPONSOR, "sponsor"
    body_of = SponsorListView.body_of
    payloads = SponsorListView.payloads


class SpeakerPhotoView(_ImageView):
    resource, key = services.SPEAKER, "speaker"
    body_of = SpeakerListView.body_of
    payloads = SpeakerListView.payloads


class AdminImageView(APIView):
    """The stored image for any owner, drafts included, so the portal can preview before publishing."""

    permission_classes = [IsAuthenticated, ManageContent]

    def get(self, request, name: str):
        with read_snapshot():
            found = public.image_file(name, public=False)
            data = found.load() if found is not None else None
        if found is None:
            raise v.not_found("There is no such image.")
        response = HttpResponse(data, content_type=found.content_type)
        for header, value in found.headers.items():
            response[header] = value
        response["Cache-Control"] = "private, no-store"
        return response


# --- the public reads (anonymous; CS-6, CS-7, CS-9) -----------------------------------------------


def _filters_refused(problem: ValueProblems) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED, "The filter is invalid.", status=400, errors=dict(problem.errors)
    )


class PublicSponsorsView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return public_json(request, public.sponsors_payload)


class PublicSpeakersView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        def build():
            try:
                kind = public.parse_kind_filter(request.query_params.get("kind"))
                event = public.parse_event_filter(request.query_params.get("event"))
            except ValueProblems as problem:
                raise _filters_refused(problem) from problem
            paginator = PublicPagination()
            page = paginator.paginate_queryset(
                public.speakers_queryset(kind=kind, event_slug=event), request, view=self
            )
            return paginator.body(public.speaker_rows(list(page)))

        return public_json(request, build)


class PublicFaqView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        def build():
            paginator = PublicPagination()
            category = cv.category_filter(request.query_params.get("category"))
            page = paginator.paginate_queryset(public.faq_queryset(category=category), request, view=self)
            return paginator.body(public.faq_rows(list(page)))

        return public_json(request, build)


class PublicContentImageView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, name: str):
        return public_bytes(request, lambda: public.image_file(name, public=True))
