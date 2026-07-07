from __future__ import annotations
import shutil
import subprocess
from pathlib import Path
from app.config import Settings


class AudioPreprocessor:
    def __init__(self, settings: Settings):
        self.settings = settings

    def normalize(self, input_path: Path, output_path: Path) -> Path:
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            raise RuntimeError('ffmpeg is not installed. Install ffmpeg or use the Docker setup.')

        cmd = [
            ffmpeg,
            '-y',
            '-i', str(input_path),
            '-ac', str(self.settings.preprocess_target_channels),
            '-ar', str(self.settings.preprocess_target_sample_rate),
            '-vn',
            '-f', 'wav',
            str(output_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f'ffmpeg failed: {result.stderr[-1000:]}')
        return output_path
