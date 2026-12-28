// SPDX-FileCopyrightText: 2026 kakabus125
// SPDX-License-Identifier: AGPL-3.0-only
// See NOTICE in the project root for additional terms under AGPLv3 section 7.

/* Launch a private embedded CPython interpreter using Windows Unicode argv. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <stdio.h>
typedef int (__cdecl *pyentry)(int, wchar_t **);
static wchar_t home[32768], path[32768], dll[32768], program[32768];
int wmain(int argc, wchar_t **argv) {
    DWORD length=GetModuleFileNameW(NULL, home, 32768);
    if (!length || length>32700 || !wcsrchr(home,L'\\')) return 1;
    *wcsrchr(home,L'\\')=0;
    swprintf(path,32768,L"%ls\\runtime",home);
    swprintf(dll,32768,L"%ls\\python314.dll",path);
    swprintf(program,32768,L"%ls\\python.exe",path);
    SetEnvironmentVariableW(L"ARGONTRACE_BIN_DIR",home);
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32|LOAD_LIBRARY_SEARCH_USER_DIRS);
    AddDllDirectory(path);
    HMODULE h=LoadLibraryExW(dll,NULL,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    pyentry run=h?(pyentry)GetProcAddress(h,"Py_Main"):NULL;
    if (!run) {
        fwprintf(stderr,L"ArgonTrace needs its runtime directory. Extract the entire archive. (%lu)\n",GetLastError());
        return 1;
    }
    wchar_t **args=calloc(argc+5,sizeof(wchar_t*));
    if (!args) return 1;
    args[0]=program;args[1]=L"-I";args[2]=L"-B";args[3]=L"-m";args[4]=L"scope";
    for(int i=1;i<argc;i++) args[i+4]=argv[i];
    int result=run(argc+4,args);
    free(args);
    return result;
}
