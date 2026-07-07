from __future__ import annotations
import argparse
import json
import requests


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('audio_path')
    parser.add_argument('--url', default='http://localhost:8000/api/voice/message')
    parser.add_argument('--mock-transcript', default='')
    args = parser.parse_args()

    with open(args.audio_path, 'rb') as f:
        files = {'audio': ('audio.webm', f, 'audio/webm')}
        data = {'mode': 'detect_intent_only', 'user_id': 'user_demo'}
        if args.mock_transcript:
            data['mock_transcript'] = args.mock_transcript
        response = requests.post(args.url, files=files, data=data, timeout=120)
    print(response.status_code)
    print(json.dumps(response.json(), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
