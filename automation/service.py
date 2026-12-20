from automation.agents import AgentUnavailable, Router, Writer
from automation.models import InputEvent, Record
from automation.storage import Store


class CaseService:
    def __init__(self, store: Store, router: Router, writer: Writer, playbook: dict[str, str]):
        self.store = store
        self.router = router
        self.writer = writer
        self.playbook = playbook

    def intake(self, event: InputEvent) -> Record:
        record, lease = self.store.claim(event)
        if lease is None:
            return record
        event_id = str(event.event_id)
        try:
            intent = self.router.classify(event.message)
        except AgentUnavailable:
            return self.store.finish(event_id, lease, intent=None, error="routing_unavailable")
        try:
            draft = self.writer.draft(event.message, intent, self.playbook[intent])
        except AgentUnavailable:
            return self.store.finish(event_id, lease, intent=intent, error="drafting_unavailable")
        return self.store.finish(event_id, lease, intent=intent, draft=draft)
