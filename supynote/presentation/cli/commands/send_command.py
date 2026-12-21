"""Command handler for the send command."""
from argparse import Namespace

from ....application.dtos.send_files_dto import SendFilesRequest
from ....application.use_cases.send_files import SendFilesUseCase


class SendCommand:
    """Handles the send command in the CLI."""

    def __init__(self, use_case: SendFilesUseCase):
        self._use_case = use_case

    def execute(self, args: Namespace) -> bool:
        response = self._use_case.execute(
            SendFilesRequest(paths=args.files, ip=getattr(args, "ip", None), port=getattr(args, "port", "8089"))
        )
        for name in response.sent:
            print(f"✅ Sent {name} to the Supernote INBOX")
        for reason in response.failures:
            print(f"❌ {reason}")
        return response.success
