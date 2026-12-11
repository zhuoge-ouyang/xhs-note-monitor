@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用独立虚拟环境打包「AIGC创作台.exe」...
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm build_app.spec
if %errorlevel% neq 0 (
    echo 打包失败，请检查上方日志。
    pause
    exit /b 1
)
echo.
echo 打包成功！成品位于：%~dp0dist\AIGC创作台.exe
pause
