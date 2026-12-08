"""
agent_bus.py - In-Memory Thread-Safe Event Bus for Multi-Agent Communication
Agents communicate using structured messages and human-readable Urdu dialogues.
"""
import time
import uuid
import threading
from typing import List, Dict, Any, Optional, Callable


class AgentMessage:
    def __init__(self, sender: str, recipient: str, msg_type: str, payload: dict, dialogue_urdu: str):
        self.msg_id = str(uuid.uuid4())[:8]
        self.sender = sender          # SCOUT, INSPECTOR, SENTINEL, GUARDIAN, COMMANDER
        self.recipient = recipient    # Specific agent or BROADCAST
        self.msg_type = msg_type      # PROPOSE_PATTERN, VERIFY_PATTERN, MACRO_STATUS, RISK_AUDIT, CONSENSUS_SIGNAL
        self.payload = payload or {}
        self.timestamp = time.time()
        self.time_str = time.strftime("%H:%M:%S", time.localtime(self.timestamp))
        self.dialogue_urdu = dialogue_urdu

    def to_dict(self) -> Dict[str, Any]:
        return {
            "msg_id": self.msg_id,
            "sender": self.sender,
            "recipient": self.recipient,
            "msg_type": self.msg_type,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "time_str": self.time_str,
            "dialogue_urdu": self.dialogue_urdu
        }


class AgentMessageBus:
    def __init__(self, max_history: int = 150):
        self.max_history = max_history
        self._history: List[AgentMessage] = []
        self._lock = threading.Lock()
        self._listeners: List[Callable[[AgentMessage], None]] = []

    def post(self, sender: str, recipient: str, msg_type: str, payload: dict, dialogue_urdu: str) -> AgentMessage:
        msg = AgentMessage(sender, recipient, msg_type, payload, dialogue_urdu)
        with self._lock:
            self._history.append(msg)
            if len(self._history) > self.max_history:
                self._history.pop(0)

        for listener in list(self._listeners):
            try:
                listener(msg)
            except Exception:
                pass
        return msg

    def get_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._history[-limit:]
            return [m.to_dict() for m in items]

    def clear(self):
        with self._lock:
            self._history.clear()

    @property
    def history(self) -> List[AgentMessage]:
        with self._lock:
            return list(self._history)

    def add_listener(self, callback: Callable[[AgentMessage], None]):
        self._listeners.append(callback)

    def subscribe(self, callback: Callable[[AgentMessage], None]):
        """Alias for add_listener."""
        self.add_listener(callback)


# Global Singleton Bus instance
bus = AgentMessageBus()
