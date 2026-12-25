# -*- coding: utf-8 -*-
"""
한컴오피스 한글 통합 패치 도구
1. PDF 변환 시 그림(사진) 화질 저하 방지 패치
   - 한컴오피스 한글 2022: HwpAppModule.dll, HwpCtrl.ocx
   - 한컴오피스 한글 2024: HwpAppModule.dll
2. 교육·공공기관용 한글 HWP -> HWPX 강제 저장 해제 패치
   - 한컴오피스 한글 2018 / 2020 / 2022 / 2024: HncOfficeEngine.dll (또는 HncOfficeEngine*.dll)
   - Hwp.exe 본체는 BitSentry(A3Dll32.dll) 무결성(Authenticode 서명) 검사를 받으므로 수정하지 않고,
     네이티브 에디션 판정 export 함수 2곳(IsGovernmentProduct / IsEducationProduct)의
     선두 3바이트를 `33 C0 C3` (xor eax, eax; ret)으로 패치 + PE CheckSum 갱신
"""

import argparse
import ctypes
import os
import re
import shutil
import struct
import sys

DEFAULT_BIN_DIRS = (
    ("한컴오피스 2018", r"C:\Program Files (x86)\Hnc\Office 2018\HOffice100\Bin"),
    ("한컴오피스 2018 (x64)", r"C:\Program Files\Hnc\Office 2018\HOffice100\Bin"),
    ("한컴오피스 2020", r"C:\Program Files (x86)\Hnc\Office 2020\HOffice110\Bin"),
    ("한컴오피스 2020 (x64)", r"C:\Program Files\Hnc\Office 2020\HOffice110\Bin"),
    ("한컴오피스 2022", r"C:\Program Files (x86)\Hnc\Office 2022\HOffice120\Bin"),
    ("한컴오피스 2022 (x64)", r"C:\Program Files\Hnc\Office 2022\HOffice120\Bin"),
    ("한컴오피스 2024", r"C:\Program Files (x86)\Hnc\Office 2024\HOffice130\Bin"),
    ("한컴오피스 2024 (x64)", r"C:\Program Files\Hnc\Office 2024\HOffice130\Bin"),
)

PDF_TARGET_FILES = ("HwpAppModule.dll", "HwpCtrl.ocx")

# HncOfficeEngine*.dll 에디션 판정 export 패치 상수
HWP_SAVE_ENGINE_PREFIX = "hncofficeengine"
ENGINE_TARGET_EXPORTS = (
    (
        "IsGovernmentProduct",
        (
            "?IsGovernmentProduct@HncCertification@HncOfficeUtil@@QAEHXZ",  # x86
            "?IsGovernmentProduct@HncCertification@HncOfficeUtil@@QEAAHXZ",  # x64
        ),
    ),
    (
        "IsEducationProduct",
        (
            "?IsEducationProduct@HncCertification@HncOfficeUtil@@QAEHXZ",  # x86
            "?IsEducationProduct@HncCertification@HncOfficeUtil@@QEAAHXZ",  # x64
        ),
    ),
)
ENGINE_PATCH_BYTES = b"\x33\xc0\xc3"  # xor eax, eax; ret (return 0 / FALSE)

# 패턴 1: 한글 2022 (비인라인 wcscmp 호출)
#   68 <va>               push offset L"Hancom PDF"
#   68 0B 40 00 00        push 0x400B          ; PrinterName
#   8B 4D 0C              mov  ecx, [ebp+0Ch]
#   E8 <rel32>            call GetString
#   50                    push eax
#   FF 15 <iat>           call [wcscmp]
#   83 C4 08              add  esp, 8
#   85 C0                 test eax, eax
#   75 5E (or EB 5E)      jne / jmp +0x5E
#   6A 14                 push 0x14            ; sizeof(CPdfTempDocHelper)
PATTERN_2022 = re.compile(
    b"\x68(.{4})\x68\x0b\x40\x00\x00\x8b\x4d\x0c\xe8.{4}\x50\xff\x15.{4}"
    b"\x83\xc4\x08\x85\xc0([\x75\xeb])\\^\x6a\x14",
    re.S,
)

# 패턴 2: 한글 2024 (인라인 wcscmp 루프 + 인라인 CPdfTempDocHelper 생성자)
#   B9 <va>               mov  ecx, offset L"Hancom PDF"
#   ... (인라인 wcscmp 루프, ~55바이트) ...
#   33 C0 EB 05 1B C0 83 C8 01
#   85 C0                 test eax, eax
#   75 <disp8> (or EB)    jne / jmp +disp8
#   6A 14                 push 0x14            ; sizeof(CPdfTempDocHelper)
PATTERN_2024 = re.compile(
    b"\xb9(.{4}).{20,80}?\x33\xc0\xeb\x05\x1b\xc0\x83\xc8\x01"
    b"\x85\xc0([\x75\xeb]).\x6a\x14",
    re.S,
)


def _parse_pe_headers(data: bytes, allow_pe64: bool = False):
    """순수 파이썬으로 PE32/PE32+ 헤더, ImageBase, CheckSum 오프셋, 섹션, DataDirectory 정보를 파싱합니다."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError("유효한 PE(MZ) 파일이 아닙니다.")
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        raise ValueError("PE 시그니처를 찾을 수 없습니다.")
    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    if opt_off + 96 > len(data):
        raise ValueError("PE Optional Header가 손상되었습니다.")
    magic = struct.unpack_from("<H", data, opt_off)[0]
    if magic == 0x10B:
        image_base = struct.unpack_from("<I", data, opt_off + 28)[0]
        dd_off = opt_off + 96
        dd_count = struct.unpack_from("<I", data, opt_off + 92)[0]
    elif magic == 0x20B and allow_pe64:
        if opt_off + 112 > len(data):
            raise ValueError("PE32+ Optional Header가 손상되었습니다.")
        image_base = struct.unpack_from("<Q", data, opt_off + 24)[0]
        dd_off = opt_off + 112
        dd_count = struct.unpack_from("<I", data, opt_off + 108)[0]
    else:
        raise ValueError(f"지원하지 않는 PE 형식입니다 (magic=0x{magic:x}).")

    checksum_off = opt_off + 64
    sections = []
    sec_off = opt_off + opt_size
    if sec_off + num_sections * 40 > len(data):
        raise ValueError("PE 섹션 테이블이 손상되었습니다.")
    for i in range(num_sections):
        s = sec_off + i * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, s + 8)
        sections.append((vaddr, vsize, rptr, rsize))
    return image_base, checksum_off, sections, magic, dd_off, dd_count


def parse_pe_info(data: bytes, allow_pe64: bool = False):
    """순수 파이썬으로 PE32(또는 PE32+) 헤더, ImageBase, 섹션 목록, CheckSum 오프셋을 파싱합니다."""
    image_base, checksum_off, sections, _, _, _ = _parse_pe_headers(data, allow_pe64=allow_pe64)
    return image_base, checksum_off, sections


def rva_to_offset(rva: int, sections) -> int:
    for vaddr, vsize, rptr, rsize in sections:
        span = max(vsize, rsize)
        if vaddr <= rva < vaddr + span:
            return rptr + (rva - vaddr)
    return -1


def offset_to_rva(off: int, sections) -> int:
    for vaddr, vsize, rptr, rsize in sections:
        if rptr <= off < rptr + rsize:
            return vaddr + (off - rptr)
    return -1


def calc_pe_checksum(data: bytes, checksum_off: int) -> int:
    """Windows ImageHlp CheckSumMappedFile과 동일한 PE 체크섬을 계산합니다."""
    length = len(data)
    buf = bytearray(data)
    buf[checksum_off : checksum_off + 4] = b"\x00\x00\x00\x00"
    if length % 2:
        buf.append(0)
    total = 0
    for (w,) in struct.iter_unpack("<H", buf):
        total += w
        total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (total + length) & 0xFFFFFFFF


def _fmt_bytes(raw: bytes) -> str:
    return " ".join(f"{b:02X}" for b in raw)


# ---------------------------------------------------------------------------
# 1. PDF 변환 시 그림 고화질 유지 패치 (HwpAppModule.dll / HwpCtrl.ocx)
# ---------------------------------------------------------------------------
def find_patch_site(data: bytes):
    image_base, checksum_off, sections = parse_pe_info(data)
    matches = []
    for label, pat in (("2022", PATTERN_2022), ("2024", PATTERN_2024)):
        for m in pat.finditer(data):
            str_va = struct.unpack_from("<I", m.group(1), 0)[0]
            str_off = rva_to_offset(str_va - image_base, sections)
            if str_off < 0:
                continue
            raw_str = data[str_off : str_off + 24]
            try:
                text = raw_str.decode("utf-16le", errors="ignore").split("\x00", 1)[0]
            except Exception:
                continue
            if text == "Hancom PDF":
                op_off = m.start(2)
                op_rva = offset_to_rva(op_off, sections)
                matches.append((op_off, op_rva, data[op_off], label))
    return image_base, checksum_off, matches


def patch_file(path: str, out_path: str = None, make_backup: bool = True) -> bool:
    if not os.path.isfile(path):
        return False

    with open(path, "rb") as f:
        data = bytearray(f.read())

    _, checksum_off, matches = find_patch_site(bytes(data))
    if len(matches) != 1:
        print(f"  [오류] 패치 지점을 정확히 1곳 찾지 못했습니다 (발견: {len(matches)}곳): {path}")
        return False

    op_off, op_rva, cur_byte, ver_tag = matches[0]
    disp8 = data[op_off + 1]
    if cur_byte == 0xEB:
        print(
            f"  [완료됨] 이미 패치되어 있습니다: {os.path.basename(path)} "
            f"[{ver_tag}] (offset=0x{op_off:X}, rva=0x{op_rva:X})"
        )
        return True

    if cur_byte != 0x75:
        print(f"  [오류] 예상치 못한 바이트 0x{cur_byte:02X} (기대값: 0x75)")
        return False

    dest = out_path or path
    if out_path is None and make_backup:
        bak = path + ".bak"
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            print(f"  [백업] 원본 저장 -> {bak}")

    # 1바이트 패치: JNE +disp8 (75 xx) -> JMP +disp8 (EB xx)
    data[op_off] = 0xEB

    # PE CheckSum 재계산 및 갱신
    new_csum = calc_pe_checksum(bytes(data), checksum_off)
    struct.pack_into("<I", data, checksum_off, new_csum)

    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)

    print(
        f"  [패치 성공] {os.path.basename(dest)} [{ver_tag}] "
        f"(offset=0x{op_off:X}, rva=0x{op_rva:X}: 75 {disp8:02X} -> EB {disp8:02X}, CheckSum=0x{new_csum:08X})"
    )
    return True


# ---------------------------------------------------------------------------
# 2. HWP -> HWPX 강제 저장 해제 패치 (HncOfficeEngine*.dll, Native Export)
# ---------------------------------------------------------------------------
def discover_engine_files(bin_dir: str):
    """HncOfficeEngine.dll을 우선 찾고, 없으면 HncOfficeEngine*.dll(백업/리소스 제외)을 반환합니다."""
    default_path = os.path.join(bin_dir, "HncOfficeEngine.dll")
    if os.path.isfile(default_path):
        return [default_path]
    if not os.path.isdir(bin_dir):
        return []
    found = []
    for name in sorted(os.listdir(bin_dir)):
        low = name.lower()
        if not low.startswith(HWP_SAVE_ENGINE_PREFIX) or not low.endswith(".dll"):
            continue
        if low.endswith(".resources.dll") or low.endswith(".bak"):
            continue
        full = os.path.join(bin_dir, name)
        if os.path.isfile(full):
            found.append(full)
    return found


def find_engine_export_sites(data: bytes):
    """
    HncOfficeEngine*.dll의 Export Table에서 IsGovernmentProduct / IsEducationProduct 함수를 찾습니다.
    반환 dict:
      - status: "ready" | "already_patched" | "not_found"
      - checksum_off: int
      - sites: list[{"label", "name", "rva", "off", "orig_bytes", "patched"}]
    """
    _, checksum_off, sections, _, dd_off, dd_count = _parse_pe_headers(data, allow_pe64=True)

    # DataDirectory[0] = Export Directory
    if dd_count < 1 or dd_off + 8 > len(data):
        return {"status": "not_found", "checksum_off": checksum_off, "sites": []}
    exp_rva, exp_sz = struct.unpack_from("<II", data, dd_off)
    if exp_rva == 0 or exp_sz < 40:
        return {"status": "not_found", "checksum_off": checksum_off, "sites": []}

    exp_off = rva_to_offset(exp_rva, sections)
    if exp_off < 0 or exp_off + 40 > len(data):
        raise ValueError("PE Export Directory 오프셋이 유효하지 않습니다.")

    num_funcs, num_names, funcs_rva, names_rva, ords_rva = struct.unpack_from("<IIIII", data, exp_off + 20)
    funcs_off = rva_to_offset(funcs_rva, sections)
    names_off = rva_to_offset(names_rva, sections)
    ords_off = rva_to_offset(ords_rva, sections)
    if funcs_off < 0 or names_off < 0 or ords_off < 0:
        raise ValueError("PE Export 테이블 오프셋이 유효하지 않습니다.")

    name_map = {}
    for label, decorated_names in ENGINE_TARGET_EXPORTS:
        for dname in decorated_names:
            name_map[dname] = label

    sites = []
    seen_labels = set()
    for i in range(num_names):
        if names_off + (i + 1) * 4 > len(data) or ords_off + (i + 1) * 2 > len(data):
            raise ValueError("PE Export 이름/서수 테이블이 손상되었습니다.")
        nrva = struct.unpack_from("<I", data, names_off + i * 4)[0]
        noff = rva_to_offset(nrva, sections)
        if noff < 0:
            continue
        end = data.find(b"\x00", noff)
        if end < 0:
            continue
        sym_name = data[noff:end].decode("ascii", errors="replace")
        if sym_name not in name_map:
            continue
        label = name_map[sym_name]
        if label in seen_labels:
            continue
        seen_labels.add(label)

        ord_idx = struct.unpack_from("<H", data, ords_off + i * 2)[0]
        if ord_idx >= num_funcs or funcs_off + (ord_idx + 1) * 4 > len(data):
            raise ValueError(f"Export 함수 서수 인덱스가 범위를 벗어났습니다: {sym_name}")
        func_rva = struct.unpack_from("<I", data, funcs_off + ord_idx * 4)[0]
        if exp_rva <= func_rva < exp_rva + exp_sz:
            raise ValueError(f"포워딩된 export 함수는 직접 패치할 수 없습니다: {sym_name}")
        func_off = rva_to_offset(func_rva, sections)
        if func_off < 0 or func_off + len(ENGINE_PATCH_BYTES) > len(data):
            raise ValueError(f"Export 함수 파일 오프셋이 유효하지 않습니다: {sym_name}")

        cur_bytes = bytes(data[func_off : func_off + len(ENGINE_PATCH_BYTES)])
        is_patched = cur_bytes == ENGINE_PATCH_BYTES
        if not is_patched and cur_bytes[0] in (0x00, 0xCC):
            raise ValueError(
                f"예상치 못한 함수 시작 바이트입니다 ({label}: {_fmt_bytes(cur_bytes)})."
            )

        sites.append(
            {
                "label": label,
                "name": sym_name,
                "rva": func_rva,
                "off": func_off,
                "orig_bytes": cur_bytes,
                "patched": is_patched,
            }
        )

    if not sites:
        return {"status": "not_found", "checksum_off": checksum_off, "sites": []}

    status = "already_patched" if all(s["patched"] for s in sites) else "ready"
    return {"status": status, "checksum_off": checksum_off, "sites": sites}


def patch_hwpx_engine_file(path: str, out_path: str = None, make_backup: bool = True) -> str:
    """
    HncOfficeEngine*.dll의 IsGovernmentProduct / IsEducationProduct 함수를
    항상 0(FALSE) 반환(`33 C0 C3`)하도록 패치합니다.
    반환 상태: "patched" | "already_patched" | "skipped" | "error"
    """
    if not os.path.isfile(path):
        return "skipped"

    with open(path, "rb") as f:
        data = bytearray(f.read())

    info = find_engine_export_sites(bytes(data))
    status = info["status"]
    sites = info["sites"]
    fname = os.path.basename(path)

    if status == "not_found":
        print(f"  [건너뜀] 강제 HWPX 전환 에디션 판정 함수가 없는 빌드입니다: {fname}")
        return "skipped"

    if status == "already_patched":
        details = ", ".join(f"{s['label']}(offset=0x{s['off']:X}, rva=0x{s['rva']:X})" for s in sites)
        print(f"  [완료됨] 이미 패치되어 있습니다: {fname} [{details}]")
        return "already_patched"

    dest = out_path or path
    if out_path is None and make_backup:
        bak = path + ".bak"
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            print(f"  [백업] 원본 저장 -> {bak}")

    patch_hex = _fmt_bytes(ENGINE_PATCH_BYTES)
    changes = []
    for s in sites:
        if s["patched"]:
            changes.append(f"{s['label']}(이미 패치됨, offset=0x{s['off']:X}, rva=0x{s['rva']:X})")
            continue
        orig_hex = _fmt_bytes(s["orig_bytes"])
        data[s["off"] : s["off"] + len(ENGINE_PATCH_BYTES)] = ENGINE_PATCH_BYTES
        changes.append(f"{s['label']}(offset=0x{s['off']:X}, rva=0x{s['rva']:X}: {orig_hex} -> {patch_hex})")

    checksum_off = info["checksum_off"]
    new_csum = calc_pe_checksum(bytes(data), checksum_off)
    struct.pack_into("<I", data, checksum_off, new_csum)

    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)

    print(f"  [패치 성공] {os.path.basename(dest)} (CheckSum=0x{new_csum:08X})")
    for c in changes:
        print(f"    - {c}")
    return "patched"


# ---------------------------------------------------------------------------
# 공통 유틸리티 및 CLI
# ---------------------------------------------------------------------------
def restore_file(path: str) -> bool:
    bak = path + ".bak"
    if not os.path.isfile(bak):
        return False
    shutil.copy2(bak, path)
    print(f"  [복구 완료] {bak} -> {path}")
    return True


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def discover_targets(bin_dir_arg: str = None):
    if bin_dir_arg:
        return [("지정 경로", bin_dir_arg)]
    targets = []
    seen = set()
    for name, d in DEFAULT_BIN_DIRS:
        if not os.path.isdir(d):
            continue
        norm = os.path.normcase(os.path.abspath(d))
        if norm in seen:
            continue
        seen.add(norm)
        targets.append((name, d))
    return targets


def main():
    parser = argparse.ArgumentParser(
        description="한컴오피스 한글 통합 패치 도구 (PDF 그림 고화질 유지 + HWP 강제 HWPX 전환 해제)"
    )
    parser.add_argument(
        "--bin-dir",
        default=None,
        help="한컴오피스 Bin 폴더 경로 (미지정 시 설치된 한글 2018/2020/2022/2024 자동 탐색)",
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help="원본을 수정하지 않고 패치된 파일을 별도 폴더에 저장할 경우 지정",
    )
    parser.add_argument(
        "--restore",
        action="store_true",
        help=".bak 백업 파일에서 원본 파일을 복구합니다",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--pdf-only",
        action="store_true",
        help="PDF 그림 고화질 패치(HwpAppModule.dll, HwpCtrl.ocx)만 적용/복구합니다",
    )
    mode_group.add_argument(
        "--hwp-save-only",
        action="store_true",
        help="HWP 강제 HWPX 전환 해제 패치(HncOfficeEngine.dll)만 적용/복구합니다",
    )
    args = parser.parse_args()

    print("=" * 72)
    print("  한글 통합 패치 (PDF 그림 고화질 유지 + HWP 강제 HWPX 전환 해제)")
    print("=" * 72)

    do_pdf = not args.hwp_save_only
    do_hwp_save = not args.pdf_only

    targets = discover_targets(args.bin_dir)
    if not targets:
        print("[오류] 설치된 한컴오피스 폴더를 찾지 못했습니다.")
        print("       --bin-dir 옵션으로 HOfficeXXX\\Bin 경로를 직접 지정해 주세요.")
        sys.exit(1)

    if args.out_dir is None and any("program files" in d.lower() for _, d in targets) and not is_admin():
        print("\n[경고] Program Files 수정에는 관리자 권한이 필요합니다.")
        print("       'apply_patch.bat'을 실행하거나 관리자 터미널에서 다시 실행하세요.")

    ok_count = 0
    error_count = 0

    for name, bin_dir in targets:
        print(f"\n[{name}] {bin_dir}")

        if do_pdf:
            for fname in PDF_TARGET_FILES:
                src = os.path.join(bin_dir, fname)
                if not os.path.isfile(src):
                    continue
                try:
                    if args.restore:
                        if restore_file(src):
                            ok_count += 1
                        else:
                            print(f"  [건너뜀] 백업 파일 없음: {src}.bak")
                    else:
                        dst = os.path.join(args.out_dir, fname) if args.out_dir else None
                        if patch_file(src, out_path=dst):
                            ok_count += 1
                        else:
                            error_count += 1
                except PermissionError:
                    print(
                        f"  [권한 오류] {src} 에 쓸 수 없습니다. "
                        "한글(Hwp.exe)을 완전히 종료하고 관리자 권한으로 실행하세요."
                    )
                    error_count += 1
                except Exception as e:
                    print(f"  [오류] {fname}: {e}")
                    error_count += 1

        if do_hwp_save:
            for src in discover_engine_files(bin_dir):
                fname = os.path.basename(src)
                try:
                    if args.restore:
                        if restore_file(src):
                            ok_count += 1
                        else:
                            print(f"  [건너뜀] 백업 파일 없음: {src}.bak")
                    else:
                        dst = os.path.join(args.out_dir, fname) if args.out_dir else None
                        result = patch_hwpx_engine_file(src, out_path=dst)
                        if result in ("patched", "already_patched"):
                            ok_count += 1
                        elif result == "error":
                            error_count += 1
                except PermissionError:
                    print(
                        f"  [권한 오류] {src} 에 쓸 수 없습니다. "
                        "한글(Hwp.exe)을 완전히 종료하고 관리자 권한으로 실행하세요."
                    )
                    error_count += 1
                except Exception as e:
                    print(f"  [오류] {fname}: {e}")
                    error_count += 1

    print("\n" + "-" * 72)
    if ok_count > 0:
        msg = f"처리 완료 ({ok_count}개 파일)."
        if error_count > 0:
            msg += f" (오류: {error_count}건)"
        print(msg)
    elif error_count == 0:
        print("적용할 대상 패치가 없습니다 (지원되지 않거나 이미 강제 HWPX 전환이 없는 빌드입니다).")
    else:
        print("처리된 파일이 없습니다. 경로와 권한, 한글 종료 여부를 확인하세요.")
        sys.exit(1)


if __name__ == "__main__":
    main()
