from django.contrib import admin
from .models import ContactRequest, Conversation, ConversationParticipant, Message


@admin.register(ContactRequest)
class ContactRequestAdmin(admin.ModelAdmin):
    list_display = ("requester", "recipient", "campus", "status", "created_at")
    list_filter = ("status", "campus")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "campus", "is_active", "updated_at")
    list_filter = ("campus", "is_active")


@admin.register(ConversationParticipant)
class ConversationParticipantAdmin(admin.ModelAdmin):
    list_display = ("conversation", "user", "joined_at", "last_read_at")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "is_read", "created_at")
    list_filter = ("is_read",)
