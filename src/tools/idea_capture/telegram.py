"""The sole, thin Telegram ingress owner for native idea capture."""

from dataclasses import dataclass
from threading import Lock

from .media import MediaValidationError, validate_media
from .models import AuditWriter, CaptureReceipt, TelegramUpdate, WorldAction


class UnauthorizedUpdate(PermissionError):
    pass


@dataclass(frozen=True)
class IngressPolicy:
    private_chat_ids: frozenset[int]
    approved_group_senders: dict[int, frozenset[int]]
    authorized_bindings: frozenset[str] = frozenset()
    require_binding: bool = False

    def hermes_access_lists(self) -> tuple[list[str], list[str], list[str]]:
        """Return ``(dm_users, group_chats, group_senders)`` for Hermes authz.

        The Demiurgos panel's config/idea-capture.yaml is the single source of
        truth for who may talk to the bot, but Hermes gates each inbound
        message before the capture hook runs. The plugin adapter seeds its
        platform extra (``allow_from`` / ``dm_policy`` / group lists) from
        these lists so an authorized panel chat never gets a pairing code.
        """
        dm_users = {str(item) for item in self.private_chat_ids}
        group_chats = {str(chat) for chat in self.approved_group_senders}
        group_senders = {
            str(sender)
            for senders in self.approved_group_senders.values()
            for sender in senders
        }
        for raw in self.authorized_bindings:
            parts = str(raw).split(":")
            if len(parts) < 4 or parts[0] != "telegram":
                continue
            chat_id, user_id = parts[1], parts[2]
            if chat_id == user_id:
                dm_users.add(user_id)
            else:
                group_chats.add(chat_id)
                group_senders.add(user_id)
        return sorted(dm_users), sorted(group_chats), sorted(group_senders)


class TelegramIngress:
    def __init__(self, policy: IngressPolicy, audit: AuditWriter):
        self.policy = policy
        self.audit = audit
        self._seen: set[tuple[str, int]] = set()
        self._seen_lock = Lock()

    def accept(self, update: TelegramUpdate, active_world: str) -> CaptureReceipt:
        if not self._authorized(update):
            self.audit({"event": "unauthorized_update", "update_id": update.update_id,
                        "chat_id": update.chat_id, "sender_id": update.sender_id})
            raise UnauthorizedUpdate("update rejected by chat policy")
        seen_key = (update.binding_key, update.update_id)
        with self._seen_lock:
            if seen_key in self._seen:
                return CaptureReceipt(update.update_id, "DUPLICATE")
        try:
            validate_media(update.media)
        except MediaValidationError as error:
            self.audit({"event": "invalid_update", "update_id": update.update_id,
                        "reason": str(error)})
            raise
        with self._seen_lock:
            self._seen.add(seen_key)
        self.audit({"event": "received", "update_id": update.update_id,
                    "media": update.media.kind.value, "world": active_world})
        return CaptureReceipt(update.update_id, "AWAITING_WORLD")

    @staticmethod
    def world_buttons() -> tuple[str, ...]:
        return ("Save", "Change world", "Cancel")

    @staticmethod
    def confirm_world(action: WorldAction, active_world: str, selected_world: str | None = None) -> str | None:
        if action is WorldAction.CANCEL:
            return None
        if action is WorldAction.SAVE:
            return active_world
        if action is WorldAction.CHANGE_WORLD and selected_world:
            return selected_world
        raise ValueError("Change world requires an explicit selected world")

    def _authorized(self, update: TelegramUpdate) -> bool:
        if self.policy.require_binding:
            return update.binding_key in self.policy.authorized_bindings
        if self.policy.authorized_bindings:
            return update.binding_key in self.policy.authorized_bindings
        if not update.is_group:
            return update.chat_id in self.policy.private_chat_ids
        return update.sender_id in self.policy.approved_group_senders.get(update.chat_id, frozenset())
