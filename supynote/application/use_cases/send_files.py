"""Use case for sending PDF and EPUB files to the device INBOX."""
from pathlib import Path

from ..dtos.send_files_dto import SendFilesRequest, SendFilesResponse
from .list_files import ListFilesUseCase

SENDABLE = {".pdf", ".epub"}


class SendFilesUseCase:
    """Uploads files to the INBOX of a Supernote device, one at a time, never overwriting."""

    def __init__(self, list_files: ListFilesUseCase):
        """Reuses the list use case's way of finding the device."""
        self._list_files = list_files

    def execute(self, request: SendFilesRequest) -> SendFilesResponse:
        from ...supernote import SendError, Supernote

        response = SendFilesResponse()
        valid = []
        for raw in request.paths:
            path = Path(raw)
            if not path.is_file():
                response.failures.append(f"{path.name or raw}: not a file we can find.")
            elif path.suffix.lower() not in SENDABLE:
                response.failures.append(f"{path.name}: only PDF and EPUB files can be sent.")
            else:
                valid.append(path)
        if not valid:
            return response

        ip = self._list_files._find_or_discover_device(request.ip)
        if not ip:
            response.failures.append("No Supernote device found. Use --ip to specify manually.")
            return response
        device = Supernote(ip, request.port)
        for path in valid:
            try:
                response.sent.append(device.send_file(path))
            except SendError as e:
                response.failures.append(f"{path.name}: {e}")
        return response
