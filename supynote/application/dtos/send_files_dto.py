"""DTOs for the Send Files use case."""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class SendFilesRequest:
    """Request DTO for sending files to the device INBOX."""

    paths: List[str]
    ip: Optional[str] = None
    port: str = "8089"


@dataclass
class SendFilesResponse:
    """Response DTO: names as they are on the device, and one plain reason per failure."""

    sent: List[str] = field(default_factory=list)
    failures: List[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.failures
