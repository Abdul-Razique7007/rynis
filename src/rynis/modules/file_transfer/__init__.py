"""Universal Drag, Drop & File Transfer Engine."""

from rynis.modules.file_transfer.discovery import (
    CATEGORY_EXTENSIONS,
    PLATFORM_MAX_MB,
    FileMetadata,
    classify_extension,
    discover_files,
    inspect_file,
)
from rynis.modules.file_transfer.transfer import FileTransferManager, TransferJob

__all__ = [
    "CATEGORY_EXTENSIONS",
    "PLATFORM_MAX_MB",
    "FileMetadata",
    "FileTransferManager",
    "TransferJob",
    "classify_extension",
    "discover_files",
    "inspect_file",
]
