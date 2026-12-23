# CutLoop 패키징 및 빌드 가이드 (.dmg / .exe)

CutLoop을 Python 설치 없이 실행할 수 있는 **macOS `.dmg`** 및 **Windows `.exe`**로 빌드하는 방법입니다.

---

## 1. 로컬에서 직접 빌드하기

### macOS (`.app` → `.dmg`)
```bash
chmod +x scripts/build_macos.sh
./scripts/build_macos.sh
```
* 결과물: `dist/CutLoop-macOS.dmg` (내부에 `CutLoop.app` + `Applications` 바로가기 포함)
* 서명되지 않은 `.dmg`를 다른 맥에서 처음 열 때 경고가 뜨면:
  ```bash
  xattr -dr com.apple.quarantine /Applications/CutLoop.app
  ```

### Windows (`.exe`)
1. `scripts\build_windows.bat`을 더블클릭하거나 명령 프롬프트에서 실행합니다.
2. 결과물: `dist\CutLoop.exe`

---

## 2. 원할 때만 수동으로 자동 빌드 실행 (GitHub Actions / Gitea Actions)

`.github/workflows/build-release.yml`은 **푸시할 때마다 자동 실행되지 않고, 직접 눌렀을 때만 실행**(`workflow_dispatch`)되도록 설정되어 있습니다.

1. 저장소의 **Actions** 탭 → **`Build CutLoop (Manual)`** 선택
2. 오른쪽 **`Run workflow`** 클릭
   * **`version`** 비워 두면: `CutLoop-macOS.dmg`, `CutLoop-Windows.exe`가 **빌드 아티팩트**로만 업로드됩니다.
   * **`version`** 입력(예: `v1.0.0`) + **`create_release`** 체크 시: 릴리즈 페이지에 두 파일이 자동 첨부됩니다.
