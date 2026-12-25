# -*- coding: utf-8 -*-
"""
한컴오피스 한글 통합 패치 도구
1. PDF 변환 시 그림(사진) 화질 저하 방지 패치
   - 한컴오피스 한글 2022: HwpAppModule.dll, HwpCtrl.ocx
   - 한컴오피스 한글 2024: HwpAppModule.dll
2. 교육·공공기관용 한글 HWP -> HWPX 강제 저장 해제 패치
   - 한컴오피스 한글 2018 / 2020 / 2022 / 2024 (.NET 기반 빌드): Hwp.exe
   - Hwp.HwpFrame / Hwp.HwpEditorFrame::ConvertToHwpxPath(ref string, ref string)
     메서드 본문을 3바이트 Tiny IL(return false)로 교체 + PE CheckSum 갱신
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
HWP_SAVE_TARGET_FILE = "Hwp.exe"

# Hwp.exe 강제 HWPX 전환 해제 대상 메타데이터 상수
HWPX_TARGET_NAMESPACE = "Hwp"
HWPX_KNOWN_TYPES = ("HwpFrame", "HwpEditorFrame")
HWPX_TARGET_METHOD = "ConvertToHwpxPath"
HWPX_TARGET_SIG = b"\x20\x02\x02\x10\x0e\x10\x0e"  # instance bool (ref string, ref string)
HWPX_PATCH_BYTES = b"\x0a\x16\x2a"  # Tiny IL header (code_size=2) + ldc.i4.0 + ret
HWPX_EDITION_METHODS = ("IsGovernmentProduct", "IsEducationProduct")
HWPX_UNIQUE_PATH_METHOD = "GetUniqueHwpxPath"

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
# 2. HWP -> HWPX 강제 저장 해제 패치 (Hwp.exe, ECMA-335 IL)
# ---------------------------------------------------------------------------
def _read_metadata_string(data: bytes, strings_off: int, idx: int) -> str:
    start = strings_off + idx
    if start < strings_off or start >= len(data):
        raise ValueError("메타데이터 #Strings 인덱스가 범위를 벗어났습니다.")
    end = data.find(b"\x00", start)
    if end < 0:
        raise ValueError("메타데이터 문자열 종단 문자를 찾지 못했습니다.")
    return data[start:end].decode("utf-8", errors="replace")


def _read_metadata_blob(data: bytes, blob_off: int, idx: int) -> bytes:
    at = blob_off + idx
    if at < blob_off or at >= len(data):
        raise ValueError("메타데이터 #Blob 인덱스가 범위를 벗어났습니다.")
    b0 = data[at]
    if (b0 & 0x80) == 0:
        length, hdr = b0, 1
    elif (b0 & 0xC0) == 0x80:
        if at + 2 > len(data):
            raise ValueError("메타데이터 #Blob 길이가 손상되었습니다.")
        length, hdr = ((b0 & 0x3F) << 8) | data[at + 1], 2
    else:
        if at + 4 > len(data):
            raise ValueError("메타데이터 #Blob 길이가 손상되었습니다.")
        length = ((b0 & 0x1F) << 24) | (data[at + 1] << 16) | (data[at + 2] << 8) | data[at + 3]
        hdr = 4
    start = at + hdr
    if start + length > len(data):
        raise ValueError("메타데이터 #Blob 데이터가 파일 범위를 벗어났습니다.")
    return data[start : start + length]


def _extract_method_body_range(data: bytes, body_off: int):
    """ECMA-335 메서드 헤더에서 (total_size, code_start, code_size)를 반환합니다."""
    if body_off < 0 or body_off >= len(data):
        raise ValueError("메서드 본문 오프셋이 범위를 벗어났습니다.")
    b0 = data[body_off]
    fmt = b0 & 0x03
    if fmt == 0x02:
        code_size = b0 >> 2
        code_start = body_off + 1
        total_size = 1 + code_size
    elif fmt == 0x03:
        if body_off + 12 > len(data):
            raise ValueError("Fat 메서드 헤더가 손상되었습니다.")
        hdr_size = (data[body_off + 1] >> 4) * 4
        code_size = struct.unpack_from("<I", data, body_off + 4)[0]
        code_start = body_off + hdr_size
        total_size = hdr_size + code_size
    else:
        raise ValueError(f"알 수 없는 IL 메서드 헤더 형식입니다 (0x{b0:02X}).")
    if code_size > 64 * 1024 or body_off + total_size > len(data):
        raise ValueError("메서드 본문 크기가 유효 범위를 벗어났습니다.")
    return total_size, code_start, code_size


def _matches_hwpx_semantics(calls) -> bool:
    """에디션 판정(IsGovernmentProduct/IsEducationProduct)이 GetUniqueHwpxPath보다 먼저 호출되는지 확인합니다."""
    edition_idx = -1
    unique_idx = -1
    for i, name in enumerate(calls):
        if edition_idx < 0 and name in HWPX_EDITION_METHODS:
            edition_idx = i
        if name == HWPX_UNIQUE_PATH_METHOD:
            unique_idx = i
            break
    return edition_idx >= 0 and unique_idx > edition_idx


def find_hwpx_patch_site(data: bytes):
    """
    Hwp.exe에서 ConvertToHwpxPath 메서드를 탐색하고 패치 가능 여부를 검사합니다.
    반환 dict:
      - status: "ready" | "already_patched" | "native" | "not_found"
      - checksum_off, token, type_name, rva, body_off, other_callers
    """
    _, checksum_off, sections, _, dd_off, dd_count = _parse_pe_headers(data, allow_pe64=True)

    # DataDirectory[14] = CLR Runtime Header
    if dd_count <= 14 or dd_off + 15 * 8 > len(data):
        return {"status": "native", "checksum_off": checksum_off}
    clr_rva, clr_sz = struct.unpack_from("<II", data, dd_off + 14 * 8)
    if clr_rva == 0 or clr_sz < 0x48:
        return {"status": "native", "checksum_off": checksum_off}

    clr_off = rva_to_offset(clr_rva, sections)
    if clr_off < 0 or clr_off + 0x48 > len(data):
        raise ValueError("CLR 헤더 오프셋이 유효하지 않습니다.")

    meta_rva, _ = struct.unpack_from("<II", data, clr_off + 8)
    cor_flags = struct.unpack_from("<I", data, clr_off + 16)[0]
    sn_rva, sn_sz = struct.unpack_from("<II", data, clr_off + 32)
    if (cor_flags & 0x08) != 0 or sn_sz > 0:
        raise ValueError(
            f"Strong Name 서명이 적용된 어셈블리입니다 (flags=0x{cor_flags:X}, sn_rva=0x{sn_rva:X}, sn_sz={sn_sz}). "
            "직접 패치 시 실행이 거부될 수 있어 중단합니다."
        )

    meta_off = rva_to_offset(meta_rva, sections)
    if meta_off < 0 or data[meta_off : meta_off + 4] != b"BSJB":
        raise ValueError("ECMA-335 메타데이터(BSJB) 시그니처를 찾지 못했습니다.")

    ver_len = struct.unpack_from("<I", data, meta_off + 12)[0]
    cursor = meta_off + 16 + ver_len
    num_streams = struct.unpack_from("<H", data, cursor + 2)[0]
    cursor += 4

    streams = {}
    for _ in range(num_streams):
        soff, ssz = struct.unpack_from("<II", data, cursor)
        cursor += 8
        end = data.find(b"\x00", cursor)
        if end < 0:
            raise ValueError("메타데이터 스트림 헤더가 손상되었습니다.")
        sname = data[cursor:end].decode("ascii", errors="replace")
        cursor = end + (((4 - ((end - cursor) % 4)) % 4) or 4)
        streams[sname] = (meta_off + soff, ssz)

    if "#-" in streams:
        raise ValueError("비압축 메타데이터 스트림(#-)은 지원하지 않습니다.")
    for req in ("#~", "#Strings", "#Blob"):
        if req not in streams:
            raise ValueError(f"필수 메타데이터 스트림({req})이 없습니다.")

    tables_off = streams["#~"][0]
    strings_off = streams["#Strings"][0]
    blob_off = streams["#Blob"][0]

    heap_sizes = data[tables_off + 6]
    valid_mask = struct.unpack_from("<Q", data, tables_off + 8)[0]
    rows = [0] * 64
    row_cursor = tables_off + 24
    for t in range(64):
        if (valid_mask >> t) & 1:
            rows[t] = struct.unpack_from("<I", data, row_cursor)[0]
            row_cursor += 4
    if heap_sizes & 0x40:
        row_cursor += 4

    # 테이블 상수 (ECMA-335 II.22)
    T_MODULE, T_TYPEREF, T_TYPEDEF, T_FIELDPTR, T_FIELD = 0x00, 0x01, 0x02, 0x03, 0x04
    T_METHODPTR, T_METHODDEF, T_PARAMPTR, T_PARAM, T_INTERFACEIMPL = 0x05, 0x06, 0x07, 0x08, 0x09
    T_MEMBERREF, T_MODULEREF, T_TYPESPEC, T_ASSEMBLYREF = 0x0A, 0x1A, 0x1B, 0x23

    if rows[T_FIELDPTR] != 0 or rows[T_METHODPTR] != 0:
        raise ValueError("간접 메타데이터 테이블(FieldPtr/MethodPtr)은 지원하지 않습니다.")

    str_sz = 4 if (heap_sizes & 0x01) else 2
    guid_sz = 4 if (heap_sizes & 0x02) else 2
    blob_sz = 4 if (heap_sizes & 0x04) else 2

    def simple(t):
        return 4 if rows[t] >= 0x10000 else 2

    def coded(bits, *ts):
        return 4 if max(rows[t] for t in ts) >= (1 << (16 - bits)) else 2

    def read_idx(off, sz):
        return struct.unpack_from("<I" if sz == 4 else "<H", data, off)[0]

    field_idx_sz = simple(T_FIELD)
    method_idx_sz = simple(T_METHODDEF)
    param_idx_sz = simple(T_PARAM)
    typedef_or_ref_sz = coded(2, T_TYPEDEF, T_TYPEREF, T_TYPESPEC)
    memberref_parent_sz = coded(3, T_TYPEDEF, T_TYPEREF, T_MODULEREF, T_METHODDEF, T_TYPESPEC)

    row_sizes = {
        T_MODULE: 2 + str_sz + 3 * guid_sz,
        T_TYPEREF: coded(2, T_MODULE, T_MODULEREF, T_ASSEMBLYREF, T_TYPEREF) + 2 * str_sz,
        T_TYPEDEF: 4 + 2 * str_sz + typedef_or_ref_sz + field_idx_sz + method_idx_sz,
        T_FIELD: 2 + str_sz + blob_sz,
        T_METHODDEF: 4 + 2 + 2 + str_sz + blob_sz + param_idx_sz,
        T_PARAMPTR: param_idx_sz,
        T_PARAM: 2 + 2 + str_sz,
        T_INTERFACEIMPL: simple(T_TYPEDEF) + typedef_or_ref_sz,
        T_MEMBERREF: memberref_parent_sz + str_sz + blob_sz,
    }

    table_offs = {}
    pos = row_cursor
    for t in (
        T_MODULE,
        T_TYPEREF,
        T_TYPEDEF,
        T_FIELDPTR,
        T_FIELD,
        T_METHODPTR,
        T_METHODDEF,
        T_PARAMPTR,
        T_PARAM,
        T_INTERFACEIMPL,
        T_MEMBERREF,
    ):
        table_offs[t] = pos
        if t in row_sizes:
            pos += rows[t] * row_sizes[t]

    td_off = table_offs[T_TYPEDEF]
    td_sz = row_sizes[T_TYPEDEF]
    md_off = table_offs[T_METHODDEF]
    md_sz = row_sizes[T_METHODDEF]
    mr_off = table_offs[T_MEMBERREF]
    mr_sz = row_sizes[T_MEMBERREF]
    method_list_field_off = 4 + 2 * str_sz + typedef_or_ref_sz + field_idx_sz

    def methods_of(type_idx):
        row = td_off + type_idx * td_sz
        first = read_idx(row + method_list_field_off, method_idx_sz)
        if type_idx + 1 < rows[T_TYPEDEF]:
            last = read_idx(row + td_sz + method_list_field_off, method_idx_sz)
        else:
            last = rows[T_METHODDEF] + 1
        return first, last

    def type_name(type_idx):
        return _read_metadata_string(data, strings_off, read_idx(td_off + type_idx * td_sz + 4, str_sz))

    def type_ns(type_idx):
        return _read_metadata_string(
            data, strings_off, read_idx(td_off + type_idx * td_sz + 4 + str_sz, str_sz)
        )

    def method_row_off(rid):
        return md_off + (rid - 1) * md_sz

    def method_name(rid):
        return _read_metadata_string(data, strings_off, read_idx(method_row_off(rid) + 8, str_sz))

    def callee_name(tok):
        tbl = tok >> 24
        rid = tok & 0xFFFFFF
        if rid == 0:
            return None
        if tbl == T_METHODDEF and rid <= rows[T_METHODDEF]:
            return method_name(rid)
        if tbl == T_MEMBERREF and rid <= rows[T_MEMBERREF]:
            at = mr_off + (rid - 1) * mr_sz
            return _read_metadata_string(data, strings_off, read_idx(at + memberref_parent_sz, str_sz))
        return None

    # 대상 메서드 후보 탐색 (알려진 타입 우선, 없으면 Hwp 네임스페이스 전체)
    known = []
    scanned = []
    for type_idx in range(rows[T_TYPEDEF]):
        if type_ns(type_idx) != HWPX_TARGET_NAMESPACE:
            continue
        tname = type_name(type_idx)
        first, last = methods_of(type_idx)
        for rid in range(first, min(last, rows[T_METHODDEF] + 1)):
            mo = method_row_off(rid)
            if _read_metadata_string(data, strings_off, read_idx(mo + 8, str_sz)) != HWPX_TARGET_METHOD:
                continue
            sig = _read_metadata_blob(data, blob_off, read_idx(mo + 8 + str_sz, blob_sz))
            if sig != HWPX_TARGET_SIG:
                continue
            (known if tname in HWPX_KNOWN_TYPES else scanned).append((rid, f"{HWPX_TARGET_NAMESPACE}.{tname}"))
            break

    candidates = known if known else scanned
    if len(candidates) == 0:
        return {"status": "not_found", "checksum_off": checksum_off}
    if len(candidates) > 1:
        names = ", ".join(f"{t} (0x06{r:06X})" for r, t in candidates)
        raise ValueError(f"대상 메서드가 여러 곳에서 발견되어 모호합니다: {names}")

    target_rid, target_type = candidates[0]
    target_rva = struct.unpack_from("<I", data, method_row_off(target_rid))[0]
    if target_rva == 0:
        raise ValueError("대상 메서드 RVA가 0입니다.")
    body_off = rva_to_offset(target_rva, sections)
    if body_off < 0 or body_off + 3 > len(data):
        raise ValueError("대상 메서드 본문 오프셋이 유효하지 않습니다.")

    # 중요: 패치 후에는 원본 IL 호출이 사라지므로 시맨틱 검사 전에 이미 패치되었는지 먼저 확인합니다.
    if bytes(data[body_off : body_off + len(HWPX_PATCH_BYTES)]) == HWPX_PATCH_BYTES:
        return {
            "status": "already_patched",
            "checksum_off": checksum_off,
            "token": 0x06000000 | target_rid,
            "type_name": target_type,
            "rva": target_rva,
            "body_off": body_off,
            "other_callers": [],
        }

    total_size, code_start, code_size = _extract_method_body_range(data, body_off)
    if total_size < len(HWPX_PATCH_BYTES):
        raise ValueError(f"대상 메서드 본문 크기({total_size}B)가 패치 크기({len(HWPX_PATCH_BYTES)}B)보다 작습니다.")

    calls = []
    il_end = code_start + code_size
    for i in range(code_start, il_end - 4):
        if data[i] in (0x28, 0x6F, 0x73):  # call / callvirt / newobj
            tok = struct.unpack_from("<I", data, i + 1)[0]
            cname = callee_name(tok)
            if cname and cname not in calls:
                calls.append(cname)

    if not _matches_hwpx_semantics(calls):
        raise ValueError(
            f"대상 메서드의 IL 호출 구조가 예상과 다릅니다 (calls={calls}). "
            "안전을 위해 패치를 중단합니다."
        )

    # 참고 경고: 대상 메서드 외에 GetUniqueHwpxPath를 참조하는 다른 메서드가 있는지 확인
    unique_tokens = set()
    for rid in range(1, rows[T_METHODDEF] + 1):
        if method_name(rid) == HWPX_UNIQUE_PATH_METHOD:
            unique_tokens.add(struct.pack("<I", 0x06000000 | rid))
    for rid in range(1, rows[T_MEMBERREF] + 1):
        at = mr_off + (rid - 1) * mr_sz
        if _read_metadata_string(data, strings_off, read_idx(at + memberref_parent_sz, str_sz)) == HWPX_UNIQUE_PATH_METHOD:
            unique_tokens.add(struct.pack("<I", 0x0A000000 | rid))

    other_callers = []
    if unique_tokens:
        # TypeDef -> 메서드 소속 매핑
        owner_map = {}
        for type_idx in range(rows[T_TYPEDEF]):
            first, last = methods_of(type_idx)
            ns = type_ns(type_idx)
            full_t = f"{ns}.{type_name(type_idx)}" if ns else type_name(type_idx)
            for rid in range(first, min(last, rows[T_METHODDEF] + 1)):
                owner_map[rid] = full_t

        for rid in range(1, rows[T_METHODDEF] + 1):
            if rid == target_rid:
                continue
            rva = struct.unpack_from("<I", data, method_row_off(rid))[0]
            if not rva:
                continue
            bo = rva_to_offset(rva, sections)
            if bo < 0 or bo >= len(data):
                continue
            try:
                _, cs, cl = _extract_method_body_range(data, bo)
            except ValueError:
                continue
            body_bytes = data[cs : cs + cl]
            for tb in unique_tokens:
                if tb in body_bytes:
                    other_callers.append(f"{owner_map.get(rid, '?')}::{method_name(rid)}")
                    break

    return {
        "status": "ready",
        "checksum_off": checksum_off,
        "token": 0x06000000 | target_rid,
        "type_name": target_type,
        "rva": target_rva,
        "body_off": body_off,
        "other_callers": other_callers,
    }


def patch_hwpx_file(path: str, out_path: str = None, make_backup: bool = True) -> str:
    """
    Hwp.exe에 HWP -> HWPX 강제 저장 해제 패치를 적용합니다.
    반환 상태: "patched" | "already_patched" | "skipped" | "error"
    """
    if not os.path.isfile(path):
        return "skipped"

    with open(path, "rb") as f:
        data = bytearray(f.read())

    info = find_hwpx_patch_site(bytes(data))
    status = info["status"]
    if status in ("native", "not_found"):
        print(f"  [건너뜀] 강제 HWPX 전환 코드가 없는 빌드입니다: {os.path.basename(path)} ({status})")
        return "skipped"

    target_desc = f"{info['type_name']}::{HWPX_TARGET_METHOD}"
    if status == "already_patched":
        print(
            f"  [완료됨] 이미 패치되어 있습니다: {os.path.basename(path)} "
            f"({target_desc}, token=0x{info['token']:08X}, offset=0x{info['body_off']:X}, rva=0x{info['rva']:X})"
        )
        return "already_patched"

    if info.get("other_callers"):
        print(
            f"  [경고] {HWPX_UNIQUE_PATH_METHOD}를 참조하는 다른 메서드가 감지되었습니다: "
            + ", ".join(info["other_callers"])
        )

    dest = out_path or path
    if out_path is None and make_backup:
        bak = path + ".bak"
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            print(f"  [백업] 원본 저장 -> {bak}")

    body_off = info["body_off"]
    orig_hex = data[body_off : body_off + len(HWPX_PATCH_BYTES)].hex().upper()
    orig_hex = " ".join(orig_hex[i : i + 2] for i in range(0, len(orig_hex), 2))
    patch_hex = " ".join(f"{b:02X}" for b in HWPX_PATCH_BYTES)

    # 3바이트 Tiny IL 패치: return false (0A 16 2A)
    data[body_off : body_off + len(HWPX_PATCH_BYTES)] = HWPX_PATCH_BYTES

    # PE CheckSum 재계산 및 갱신
    checksum_off = info["checksum_off"]
    new_csum = calc_pe_checksum(bytes(data), checksum_off)
    struct.pack_into("<I", data, checksum_off, new_csum)

    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)

    print(
        f"  [패치 성공] {os.path.basename(dest)} "
        f"({target_desc}, token=0x{info['token']:08X}, offset=0x{body_off:X}, rva=0x{info['rva']:X}: "
        f"{orig_hex} -> {patch_hex}, CheckSum=0x{new_csum:08X})"
    )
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
        help="HWP 강제 HWPX 전환 해제 패치(Hwp.exe)만 적용/복구합니다",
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
            src = os.path.join(bin_dir, HWP_SAVE_TARGET_FILE)
            if os.path.isfile(src):
                try:
                    if args.restore:
                        if restore_file(src):
                            ok_count += 1
                        else:
                            print(f"  [건너뜀] 백업 파일 없음: {src}.bak")
                    else:
                        dst = os.path.join(args.out_dir, HWP_SAVE_TARGET_FILE) if args.out_dir else None
                        result = patch_hwpx_file(src, out_path=dst)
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
                    print(f"  [오류] {HWP_SAVE_TARGET_FILE}: {e}")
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
