"""Hostel accommodation requests: one per participant, reviewed by an Admin in the Admin Portal.

A participant asks for a hostel room for the festival: gender (for the hostel), AC or non-AC, the nights,
arrival, an emergency contact, and food and health notes. An Admin approves, waitlists or rejects it, with an
optional note the participant sees. Nothing here is billed: the module records requests and decisions only.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Gender(models.TextChoices):
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"


class RoomType(models.TextChoices):
    AC = "AC", "AC"
    NON_AC = "NON_AC", "Non-AC"


class Food(models.TextChoices):
    VEG = "VEG", "Vegetarian"
    JAIN = "JAIN", "Jain"


class Travel(models.TextChoices):
    BUS = "BUS", "Bus"
    TRAIN = "TRAIN", "Train"
    OWN = "OWN_VEHICLE", "Own vehicle"
    OTHER = "OTHER", "Other"


class Arrival(models.TextChoices):
    MORNING = "MORNING", "Morning (before 12 PM)"
    AFTERNOON = "AFTERNOON", "Afternoon (12–5 PM)"
    EVENING = "EVENING", "Evening (5–9 PM)"
    NIGHT = "NIGHT", "Late night (after 9 PM)"


class RequestStatus(models.TextChoices):
    PENDING = "PENDING", "Waiting for review"
    APPROVED = "APPROVED", "Approved"
    WAITLISTED = "WAITLISTED", "Waitlisted"
    REJECTED = "REJECTED", "Not approved"


class HostelRequest(models.Model):
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hostel_request"
    )
    gender = models.CharField(max_length=8, choices=Gender.choices)
    room_type = models.CharField(max_length=8, choices=RoomType.choices)
    check_in = models.DateField()
    check_out = models.DateField()
    arrival = models.CharField(max_length=12, choices=Arrival.choices)
    travel_mode = models.CharField(max_length=12, choices=Travel.choices)
    travelling_from = models.CharField(max_length=100)
    emergency_name = models.CharField(max_length=120)
    emergency_relation = models.CharField(max_length=60)
    emergency_phone = models.CharField(max_length=10)
    food = models.CharField(max_length=8, choices=Food.choices)
    medical = models.TextField(blank=True, default="")
    accessibility = models.TextField(blank=True, default="")
    roommates = models.CharField(max_length=300, blank=True, default="")
    status = models.CharField(max_length=12, choices=RequestStatus.choices, default=RequestStatus.PENDING)
    decision_note = models.CharField(max_length=500, blank=True, default="")  # shown to the participant
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["status", "created_at"], name="accommodation_status_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(check_out__gt=F("check_in")), name="accommodation_checkout_after_in"
            ),
        ]

    def __str__(self) -> str:
        return f"HostelRequest({self.account_id}, {self.status})"
