@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo 파이썬이 없어요. https://www.python.org/downloads/ 에서 설치해 주세요.
  echo 설치할 때 "Add python.exe to PATH" 를 꼭 체크!
  pause
  exit /b
)
python -c "import PIL, anthropic" >nul 2>nul
if errorlevel 1 (
  echo 처음 실행이라 필요한 부품을 설치하는 중이에요...
  python -m pip install --user pillow anthropic
)
start "" pythonw pet.py
