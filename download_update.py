# -*- coding: utf-8 -*-
"""
한컴오피스 2022 / 2024 공식 보안 업데이트 파일(EXE) 다운로드 스크립트
- 한컴 공식 CDN(cdn.hancom.com)에서 Referer 헤더를 포함해 수동 패치 파일을 내려받습니다.
- 외부 패키지(requests 등) 없이 파이썬 표준 라이브러리만으로 동작합니다.
"""

import argparse
import os
import sys
import urllib.error
import urllib.request

CDN_BASE = "https://cdn.hancom.com/pds/hnc/Product/Patch/Office"

# 확인된 최신 공식 업데이트 날짜 (필요 시 --date 옵션으로 다른 날짜 지정 가능)
DEFAULT_DATES = {
    "2022": "20261123",  # 12.0.0.4645
    "2024": "20261208",  # 13.0.0.4306
}

HEADERS = {
    "Referer": "https://www.hancom.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/138.0.0.0 Safari/537.36 Edg/138.0.0.0"
    ),
}


def build_url(office_ver: str, date_str: str) -> str:
    return f"{CDN_BASE}/HOffice{office_ver}Update_{date_str}.exe"


def download_file(url: str, out_dir: str, check_only: bool = False) -> str:
    file_name = os.path.basename(url)
    os.makedirs(out_dir, exist_ok=True)
    full_path = os.path.join(out_dir, file_name)

    if check_only:
        req = urllib.request.Request(url, headers=HEADERS, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as resp:
            total_size = int(resp.headers.get("Content-Length", 0))
            last_mod = resp.headers.get("Last-Modified", "-")
            if total_size < 1_000_000:
                raise RuntimeError(f"유효한 패치 파일이 아닙니다 (Content-Length={total_size}). 날짜를 확인하세요.")
            print(f"[확인 완료] {url}")
            print(f"  파일 크기: {total_size / (1024 * 1024):.2f} MB | 수정일: {last_mod}")
            return full_path

    print(f"다운로드 URL : {url}")
    print(f"저장 경로    : {full_path}")
    print("다운로드를 시작합니다...")

    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as resp:
        total_size = int(resp.headers.get("Content-Length", 0))
        if total_size and total_size < 1_000_000:
            raise RuntimeError(f"유효한 패치 파일이 아닙니다 (Content-Length={total_size}). 날짜를 확인하세요.")

        downloaded = 0
        chunk_size = 65536
        with open(full_path, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total_size > 0:
                    done = int(50 * downloaded / total_size)
                    bar = "=" * done + " " * (50 - done)
                    print(
                        f"\r[{bar}] {downloaded / (1024 * 1024):.2f} MB / {total_size / (1024 * 1024):.2f} MB",
                        end="",
                        flush=True,
                    )
                else:
                    print(f"\r다운로드 중... {downloaded / (1024 * 1024):.2f} MB", end="", flush=True)

    print(f"\n\n'{file_name}' 다운로드 완료.")
    return full_path


def main():
    default_downloads = os.path.join(os.path.expanduser("~"), "Downloads")

    parser = argparse.ArgumentParser(description="한컴오피스 2022/2024 공식 업데이트 패치(EXE) 다운로더")
    parser.add_argument(
        "--version",
        choices=("2022", "2024"),
        default="2022",
        help="한컴오피스 버전 선택 (기본값: 2022)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="업데이트 날짜 YYYYMMDD (예: 20261123, 20240123 / 미지정 시 기본 최신 날짜 사용)",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="직접 지정할 다운로드 URL (지정 시 --version, --date 무시)",
    )
    parser.add_argument(
        "--out-dir",
        default=default_downloads,
        help=f"저장 폴더 경로 (기본값: {default_downloads})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="다운로드하지 않고 파일 존재 여부와 크기만 확인",
    )
    args = parser.parse_args()

    url = args.url or build_url(args.version, args.date or DEFAULT_DATES[args.version])

    try:
        download_file(url, args.out_dir, check_only=args.check)
    except urllib.error.HTTPError as e:
        print(f"\n[HTTP 오류] {e.code} {e.reason} — URL 또는 업데이트 날짜를 확인하세요.\n  URL: {url}")
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"\n[네트워크 오류] {e.reason}")
        sys.exit(1)
    except Exception as e:
        print(f"\n[오류] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
