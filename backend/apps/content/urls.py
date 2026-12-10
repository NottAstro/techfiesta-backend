"""Content routes (slice 4.2a, plan §6). Admin routes are non-public (401 when anonymous); the four public
routes are GET only and listed in `PUBLIC_CONTENT_VIEWS` (CS-8).

The image route's converter admits only a generated name (32 hex digits and `.jpg` or `.png`), so any other
path under `/api/content/images/` is the catch-all's 404, and no name with a dot, slash or traversal reaches a
view."""

from django.urls import path, register_converter

from . import views


class ImageNameConverter:
    regex = r"[0-9a-f]{32}\.(?:jpg|png)"

    def to_python(self, value: str) -> str:
        return value

    def to_url(self, value: str) -> str:
        return value


register_converter(ImageNameConverter, "imgname")

urlpatterns = [
    # Public (anonymous, GET and HEAD).
    path("sponsors", views.PublicSponsorsView.as_view(), name="public-sponsors"),
    path("speakers", views.PublicSpeakersView.as_view(), name="public-speakers"),
    path("faq", views.PublicFaqView.as_view(), name="public-faq"),
    path(
        "content/images/<imgname:name>", views.PublicContentImageView.as_view(), name="public-content-image"
    ),
    # Admin (MANAGE_CONTENT).
    path("admin/sponsor-tiers", views.SponsorTierListView.as_view(), name="admin-sponsor-tiers"),
    path("admin/sponsor-tiers/<int:pk>", views.SponsorTierDetailView.as_view(), name="admin-sponsor-tier"),
    path("admin/sponsors", views.SponsorListView.as_view(), name="admin-sponsors"),
    path("admin/sponsors/<int:pk>", views.SponsorDetailView.as_view(), name="admin-sponsor"),
    path("admin/sponsors/<int:pk>/logo", views.SponsorLogoView.as_view(), name="admin-sponsor-logo"),
    path("admin/speakers", views.SpeakerListView.as_view(), name="admin-speakers"),
    path("admin/speakers/<int:pk>", views.SpeakerDetailView.as_view(), name="admin-speaker"),
    path("admin/speakers/<int:pk>/photo", views.SpeakerPhotoView.as_view(), name="admin-speaker-photo"),
    path("admin/faq", views.FaqListView.as_view(), name="admin-faq-entries"),
    path("admin/faq/<int:pk>", views.FaqDetailView.as_view(), name="admin-faq-entry"),
    path("admin/content/images/<imgname:name>", views.AdminImageView.as_view(), name="admin-content-image"),
]
