# 한글 통합 패치 (PDF 사진 고화질 유지 + HWP 강제 HWPX 저장 해제)

한컴오피스 **한글**의 최신 보안 업데이트 환경에서 발생하는 두 가지 불편을 한 번에 해결하는 패치 도구입니다.

1. **PDF 변환 시 그림(사진) 화질 저하 방지** — 한글 2022 / 2024 (`HwpAppModule.dll`, `HwpCtrl.ocx`)
2. **교육·공공기관용 HWP → HWPX 강제 저장 해제** — 한글 2018 / 2020 / 2022 / 2024 .NET 기반 빌드 (`Hwp.exe`)

> **한 줄 요약**  
> 최신 보안 업데이트 상태에서 **원본 사진 고화질 PDF 변환**과 **기존 HWP 형식 저장 유지**를 동시에 적용합니다.

---

## 왜 이런 문제가 생기나요? (쉬운 설명)

1. 한글 2022·2024에는 PDF로 저장하기 직전에 문서 안의 모든 그림을 강제로 축소·재변환하는 기능이 들어 있습니다.
2. **한글 2022 `2024년 1월 23일` (`12.0.0.3650`) 업데이트까지는** 프로그램 내부 버그 때문에 이 축소 기능이 PDF 출력용 임시 문서에 적용되지 않았고, 덕분에 결과물 PDF에 **원본 고화질 사진이 그대로 유지**되었습니다.
3. **한글 2022 `2024년 6월 24일` (`12.0.0.3747`) 이후 업데이트 및 한글 2024**에서는 이 버그가 수정되면서, PDF 저장 시마다 사진이 문서 배치 크기 기준(300~600 DPI)으로 강제 리사이징·재인코딩되어 확대 시 화질이 떨어지게 되었습니다.
4. 이 패치는 PDF 변환 직전에 실행되는 **강제 그림 축소 단계만 건너뛰도록** 바이너리의 분기 1바이트를 수정합니다.

### 패치 적용 시 장점
- **최신 보안 업데이트 유지**: 보안 취약점 패치를 모두 적용한 최신 버전에서 그대로 사용 가능
- **한글 2022 · 2024 모두 지원**: PC에 설치된 버전을 자동으로 찾아 패치
- **원본 고화질 유지**: 사진·캡처·도표 등이 다운샘플링/재인코딩 없이 원본 해상도 그대로 PDF에 포함
- **원본 문서 훼손 방지**: `20240123` 버전에서 PDF 저장만 해도 열려 있던 원본 HWP의 그림이 건드려져 저장 확인창이 뜨던 버그도 없음
- **PDF 변환 속도 향상**: 임시 문서 복제 및 일괄 이미지 재변환 과정이 생략되어 대용량 문서 변환이 빨라짐
- **안전한 백업 및 복구**: 원본 파일(`.bak`)을 자동 백업하며 언제든 원클릭으로 원상 복구 가능

---

## 지원 환경

- **OS**: Windows 10 / 11
- **대상 제품**:
  - **한컴오피스 한글 2022** (`12.0.0.3747` ~ `12.0.0.4645` 및 향후 2022 업데이트) — `HwpAppModule.dll`, `HwpCtrl.ocx`
  - **한컴오피스 한글 2024** (`13.0.0.x` ~ `13.0.0.4306` 및 향후 2024 업데이트) — `HwpAppModule.dll`
- **필수 요구사항**: [Python 3](https://www.python.org/downloads/) (추가 패키지 설치 불필요, 표준 라이브러리만 사용)

---

## 사용 방법

1. **한컴오피스 2022 또는 2024를 최신 보안 업데이트로 설치**합니다.
   - 공식 수동 업데이트 파일이 필요하면 포함된 `download_update.py`로 한컴 공식 CDN에서 바로 내려받을 수 있습니다.
     ```bash
     # 한컴오피스 2022 최신 업데이트 다운로드 (기본: Downloads 폴더)
     python download_update.py --version 2022

     # 한컴오피스 2024 최신 업데이트 다운로드
     python download_update.py --version 2024

     # 특정 날짜 버전 지정 다운로드 (예: 20240123)
     python download_update.py --version 2022 --date 20240123
     ```
2. 실행 중인 **한글(`Hwp.exe`)을 완전히 종료**합니다.
3. 이 저장소를 다운로드한 뒤 **`apply_patch.bat`** 를 더블클릭합니다.
   - 관리자 권한(UAC) 요청 창이 뜨면 **예**를 누릅니다.
   - 설치된 한글 2022 / 2024 경로를 자동으로 찾아 원본을 `.bak`로 백업한 뒤 패치를 적용합니다.
4. 완료 메시지가 나오면 한글을 실행해서 PDF로 저장해 보세요.

### 터미널(CLI)에서 직접 실행하기

관리자 권한 PowerShell 또는 명령 프롬프트에서:

```bash
# 설치된 한글 자동 감지 및 전체 패치 적용 (PDF 고화질 + HWP 저장 유지)
python patch.py

# PDF 그림 고화질 패치만 적용
python patch.py --pdf-only

# HWP 강제 HWPX 전환 해제 패치만 적용
python patch.py --hwp-save-only

# 설치 경로가 기본값과 다른 경우
python patch.py --bin-dir "D:\Hnc\Office 2024\HOffice130\Bin"

# 원본 복구 (HwpAppModule.dll, HwpCtrl.ocx, Hwp.exe)
python patch.py --restore
```

---

## 원본 복구 방법

1. 실행 중인 한글을 완전히 종료합니다.
2. **`restore_original.bat`** 를 더블클릭하고 관리자 권한을 승인합니다.
3. 백업해 둔 `.bak` 파일에서 원본 파일이 100% 동일하게 복구됩니다.

---

## 자주 묻는 질문 (FAQ)

**Q. 나중에 한컴오피스 보안 업데이트를 또 설치하면 어떻게 되나요?**  
업데이트가 `HwpAppModule.dll`을 새 파일로 덮어쓰므로 패치가 초기화됩니다. 업데이트 후 `apply_patch.bat`을 한 번 더 실행해 주시면 됩니다. (고정 오프셋이 아닌 바이트 패턴 기반으로 위치를 찾으므로 새 버전에서도 자동으로 동작합니다.)

**Q. PDF 파일 용량이 커질 수 있나요?**  
네. 사진을 강제로 축소하지 않고 원본 해상도를 유지하기 때문에, 고해상도 사진이 많이 들어간 문서일수록 PDF 용량이 커질 수 있습니다.

**Q. `[PDF로 저장하기]`, `[다른 이름으로 저장 → PDF]`, `[인쇄 → Hancom PDF]` 모두 적용되나요?**  
네. 세 가지 방식 모두 `HwpAppModule.dll`의 동일한 출력 경로를 거치므로 모두 원본 고화질이 유지됩니다.

---

<details>
<summary><strong>🔧 기술 분석 상세 보기 (개발자 / 역공학 참고용)</strong></summary>

### 1. PDF 변환 파이프라인 및 원인

한글 2022(`20240123`, `20250211`, `20261123`) 및 한글 2024(`20261208`, `13.0.0.4306`) 바이너리 비교 결과:

- PDF 생성 엔진인 `HNCE2PTP.dll` (`CEMF2PDFTranscoder`, `EMFTranscoder`, `PDFGraphics`, `BitmapImage`, `JpgImage`) 및 `HwpApp.dll`의 `CreateEnhMetaFileW` 호출부는 이미지 품질 관련 로직 변화가 없습니다.
- `HwpAppModule.dll` (및 2022의 `HwpCtrl.ocx`)의 `DoPrint()` 함수 내부에서 프린터 이름이 `"Hancom PDF"`일 때 `CPdfTempDocHelper(1)` 객체를 생성하여 다음 순서로 동작합니다.
  1. `CopyDocToTempDoc()`: 현재 문서를 임시 HWP로 저장 후 숨겨진 `m_pTempDoc`으로 로드
  2. `OptimizeImages()`: 액션 `PictureSaveAsAll` (`0xD270`, 파라미터셋 `SaveAsImage` `0x24F`) 실행
     - `ResizeImage (0x4001) = 1`, `DelCutting (0x4002) = 1`, `SaveAsFormat (0x4003) = 0x1B (PNG)`, `SaveDpiX/Y (0x4004/0x4005) = 300/500/600`
  3. 인쇄 대상 문서를 `m_pTempDoc`으로 교체한 뒤 출력 진행

- **한글 2022 `20240123` (`12.0.0.3650`)**: `OptimizeImages()`가 실수로 `m_pTempDoc` 대신 열려 있던 원본 문서(`pView->GetDoc()`)에 `PictureSaveAsAll`을 실행해, PDF 출력용 `m_pTempDoc`에는 원본 고화질 그림이 그대로 유지되었습니다.
- **한글 2022 `20240624` (`12.0.0.3747`) 이후 및 한글 2024 (`13.0.0.x`)**: `m_pTempDoc`에 정상 실행되도록 수정되면서 PDF 저장 시 모든 그림이 강제 리사이징·재인코딩됩니다.

### 2. 패치 상세 (1바이트)

`DoPrint()` 내부의 `"Hancom PDF"` 비교 분기를 무조건 점프(`JMP`)로 변경하여 `CPdfTempDocHelper` 생성 자체를 건너뜁니다.

```asm
; 한글 2022 (비인라인 wcscmp)
test eax, eax
jne  +0x5E                  ; 75 5E  -->  EB 5E (jmp +0x5E)
push 0x14                   ; new CPdfTempDocHelper(1)

; 한글 2024 (인라인 wcscmp)
test eax, eax
jne  +0x47                  ; 75 47  -->  EB 47 (jmp +0x47)
push 0x14                   ; new CPdfTempDocHelper(1)
```

| 제품 / 버전 | 파일 | RVA | 파일 오프셋 | 패치 전 → 후 |
| --- | --- | --- | --- | --- |
| 한글 2022 `20250211` (`12.0.0.4204`) | `HwpAppModule.dll` | `0x1B01E9` | `0x1AF5E9` | `75 5E` → `EB 5E` |
| 한글 2022 `20250211` (`12.0.0.4204`) | `HwpCtrl.ocx` | `0x12D0C9` | `0x12C4C9` | `75 5E` → `EB 5E` |
| 한글 2022 `20261123` (`12.0.0.4645`) | `HwpAppModule.dll` | `0x1B0009` | `0x1AF409` | `75 5E` → `EB 5E` |
| 한글 2022 `20261123` (`12.0.0.4645`) | `HwpCtrl.ocx` | `0x12D269` | `0x12C669` | `75 5E` → `EB 5E` |
| 한글 2024 `20261208` (`13.0.0.4306`) | `HwpAppModule.dll` | `0x1E93CD` | `0x1E87CD` | `75 47` → `EB 47` |

패치 후 PE OptionalHeader의 `CheckSum` 필드도 표준 PE 체크섬 알고리즘으로 재계산하여 갱신합니다.

### 3. 교육·공공기관용 HWP → HWPX 강제 저장 해제 패치 (`Hwp.exe`, 3바이트)

.NET 기반 한글 2018 / 2020 / 2022 / 2024의 `Hwp.exe`에는 저장 시 에디션을 판별해 `.hwp` 경로를 `.hwpx`로 전환하는 `ConvertToHwpxPath(ref string, ref string)` 메서드가 들어 있습니다.

- `patch.py`는 순수 파이썬 ECMA-335 메타데이터 파서로 `Hwp.HwpFrame` / `Hwp.HwpEditorFrame` (없으면 `Hwp.*` 네임스페이스 전체)에서 정확한 시그니처(`20 02 02 10 0E 10 0E`)의 `ConvertToHwpxPath` 메서드를 찾습니다.
- Strong Name 서명 여부(`COR_FLAGS & 0x08` / StrongName 디렉터리 크기)와 IL 호출 순서(`IsGovernmentProduct` 또는 `IsEducationProduct` → `GetUniqueHwpxPath`)를 확인한 뒤, 메서드 본문 시작 3바이트를 Tiny IL(`return false`)로 교체합니다.

```il
; 패치 전: Fat IL 헤더 + 에디션 판별 + GetUniqueHwpxPath 호출
; 패치 후: 3바이트 Tiny IL 헤더 (코드 크기 2바이트)
0A        ; Tiny header (code_size = 2)
16        ; ldc.i4.0
2A        ; ret
```

| 제품 / 버전 | 파일 | 메서드 | 토큰 | RVA | 파일 오프셋 | 패치 바이트 |
| --- | --- | --- | --- | --- | --- | --- |
| 한글 2022 `12.0.0.4645` (교육기관용) | `Hwp.exe` | `Hwp.HwpFrame::ConvertToHwpxPath` | `0x06000244` | `0x117FC` | `0xF9FC` | `0A 16 2A` |

패치 후 PE OptionalHeader의 `CheckSum`도 동일하게 재계산하여 갱신합니다. 기존 `.hwpx` 파일이나 **[다른 이름으로 저장 → HWPX]** 동작은 영향받지 않습니다.

</details>

---

## 주의 및 면책 조항

- 이 프로젝트는 개인 연구 및 문제 해결 목적의 **비공식 패치 스크립트**이며, ㈜한글과컴퓨터와 무관합니다.
- 이 저장소에는 한컴오피스의 저작권 파일(`.exe`, `.dll`, `.ocx`)이 일절 포함되어 있지 않으며, 사용자가 정품 설치한 로컬 파일에만 패치를 적용합니다.
- 패치 적용 및 사용에 따른 책임은 사용자 본인에게 있습니다.
