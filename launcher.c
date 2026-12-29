/* Starts the app in runtime\. If that cannot run on this computer, falls back to the
   plain Python that ships next to it. */
#include <windows.h>
#include <wchar.h>
static WCHAR dir[4096], exe[5000], cmd[12000];
static HANDLE start(const WCHAR *format_exe, const WCHAR *format_cmd) {
    swprintf(exe, 5000, format_exe, dir);
    if (GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES) return NULL;
    swprintf(cmd, 12000, format_cmd, exe, dir);
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, BELOW_NORMAL_PRIORITY_CLASS, NULL, dir, &si, &pi))
        return NULL;
    CloseHandle(pi.hThread);
    return pi.hProcess;
}
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) {
    DWORD n = GetModuleFileNameW(NULL, dir, 4096), code = 0;
    if (!n || n >= 4096) return 1;
    *wcsrchr(dir, L'\\') = 0;
    SetErrorMode(SEM_FAILCRITICALERRORS);           /* no system popup if the first try fails */
    HANDLE p = start(L"%ls\\runtime\\Helldivers Discord RPC (unofficial).exe", L"\"%ls\"");
    if (p && WaitForSingleObject(p, 2500) == WAIT_TIMEOUT) return 0;
    if (p && GetExitCodeProcess(p, &code) && code == 0) return 0;
    SetErrorMode(0);
    if (start(L"%ls\\runtime\\pythonw.exe", L"\"%ls\" -s -E \"%ls\\app\\hd2_status.py\"")) return 0;
    MessageBoxW(NULL, L"The app could not start. Extract the whole zip first, then open the app from the extracted folder.",
                L"Helldivers Discord RPC (unofficial)", MB_ICONERROR);
    return 1;
}
