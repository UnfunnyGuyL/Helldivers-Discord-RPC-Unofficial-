/* The app itself. Lives in runtime\ next to python313.dll, so Python finds its
   files the same way pythonw.exe does, and runs ..\app\hd2_status.py. */
#include <windows.h>
#include <wchar.h>
__declspec(dllimport) int Py_Main(int argc, wchar_t **argv);
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) {
    static WCHAR exe[4096], script[4200];
    DWORD n = GetModuleFileNameW(NULL, exe, 4096);
    if (!n || n >= 4096) return 1;
    wcscpy(script, exe);
    *wcsrchr(script, L'\\') = 0;            /* ...\runtime */
    WCHAR *up = wcsrchr(script, L'\\');
    if (!up) return 1;
    wcscpy(up, L"\\app\\hd2_status.py");
    WCHAR *argv[] = { exe, L"-s", L"-E", script, NULL };
    return Py_Main(4, argv);
}
