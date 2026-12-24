#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <string>
#include <stdexcept>
#include <algorithm>
#include <cstring>

// Exact MSVC x64 layouts for videoeditor.dll 6.0.0.11707 only.
// No STL object is constructed, resized or destroyed across the DLL boundary.
template<class T> T read(const void* p) { T v; std::memcpy(&v,p,sizeof(v)); return v; }
std::wstring wide(const std::string& s) {
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),(int)s.size(),nullptr,0);
    if(!n && !s.empty()) throw std::runtime_error("Invalid UTF-8 path");
    std::wstring w(n,0); MultiByteToWideChar(CP_UTF8,0,s.data(),(int)s.size(),w.data(),n); return w;
}
std::wstring stringAt(char* p) {
    auto n=read<size_t>(p+16), cap=read<size_t>(p+24);
    if(n>32767 || n>cap) throw std::runtime_error("Invalid native path layout");
    return wide(std::string(cap<16?p:read<char*>(p),n));
}
std::wstring home() {
    wchar_t s[32768]; DWORD n=GetModuleFileNameW(nullptr,s,32768);
    if(!n || n==32768) throw std::runtime_error("Executable path unavailable");
    std::wstring p(s,n); return p.substr(0,p.find_last_of(L"\\/"));
}
std::wstring quote(const std::wstring& s) {
    std::wstring out=L"\""; size_t slashes=0;
    for(wchar_t c:s) { if(c==L'\\') { ++slashes; continue; }
        out.append(slashes*(c==L'\"'?2:1),L'\\'); slashes=0;
        if(c==L'\"') out+=L'\\'; out+=c;
    } out.append(slashes*2,L'\\'); return out+L'\"';
}
std::wstring setting(const wchar_t* key,const wchar_t* fallback=L"") {
    wchar_t out[32768]; auto ini=home()+L"\\blur_config.ini";
    GetPrivateProfileStringW(L"bridge",key,fallback,out,32768,ini.c_str()); return out;
}
std::wstring blurSetting(const wchar_t* key,const wchar_t* fallback=L"") {
    wchar_t out[256]; auto ini=home()+L"\\blur_config.ini";
    GetPrivateProfileStringW(L"blur",key,fallback,out,256,ini.c_str()); return out;
}
bool blurSelected() {
    if(setting(L"enabled",L"1")==L"0") return false;
    wchar_t value[32]{}; auto ini=home()+L"\\blur_owner.ini";
    GetPrivateProfileStringW(L"owner",L"engine",L"native",value,32,ini.c_str());
    return std::wstring(value)==L"blur";
}
std::wstring absolute(std::wstring p) {
    if(p.size()>1 && (p[1]==L':' || p[0]==L'\\')) return p;
    return home()+L"\\"+p;
}
void log(const std::string& s) {
    auto p=home()+L"\\blur_bridge.log";
    HANDLE f=CreateFileW(p.c_str(),FILE_APPEND_DATA,FILE_SHARE_READ|FILE_SHARE_WRITE,nullptr,OPEN_ALWAYS,0,nullptr);
    if(f!=INVALID_HANDLE_VALUE) { DWORD n; auto line=s+"\r\n"; WriteFile(f,line.data(),(DWORD)line.size(),&n,nullptr); CloseHandle(f); }
}
std::string jsonString(const std::string& s) {
    std::string out="\"";
    for(unsigned char c:s) {
        if(c=='"' || c=='\\') {out+='\\';out+=c;}
        else if(c<32) { const char* hex="0123456789abcdef"; out+="\\u00";out+=hex[c>>4];out+=hex[c&15]; }
        else out+=c;
    }
    return out+'"';
}
struct TaskStatus {
    double percent=0;
    std::wstring mode=L"clip";
    ULONGLONG lastWrite=0;
    std::string id=std::to_string(GetCurrentProcessId())+"-"+std::to_string(GetCurrentThreadId())+"-"+std::to_string(GetTickCount64());
    void write(const char* phase,double value,const std::string& message="",bool throttle=false) {
        percent=value;
        auto now=GetTickCount64();
        if(throttle && lastWrite && now-lastWrite<250) return;
        lastWrite=now;
        try {
            auto target=home()+L"\\blur_status.ini";
            auto temp=target+L"."+std::to_wstring(GetCurrentProcessId())+L"."+std::to_wstring(GetCurrentThreadId())+L".tmp";
            std::string mode_utf8; for(wchar_t c:mode) mode_utf8+=(char)c;
            std::string data="[task]\ntask_id="+id+"\nphase="+phase+"\nprogress="+std::to_string(value)+"\nmode="+mode_utf8+"\nmessage="+jsonString(message)+"\n";
            HANDLE f=CreateFileW(temp.c_str(),GENERIC_WRITE,FILE_SHARE_READ,nullptr,CREATE_ALWAYS,0,nullptr);
            if(f==INVALID_HANDLE_VALUE) return;
            DWORD n=0; bool ok=WriteFile(f,data.data(),(DWORD)data.size(),&n,nullptr) && n==data.size();
            CloseHandle(f);
            if(!ok || !MoveFileExW(temp.c_str(),target.c_str(),MOVEFILE_REPLACE_EXISTING)) DeleteFileW(temp.c_str());
        } catch(...) { /* A status display failure must not fail rendering. */ }
    }
};
struct Handle {
    HANDLE h=nullptr; ~Handle(){if(h && h!=INVALID_HANDLE_VALUE) CloseHandle(h);}
    Handle()=default; Handle(const Handle&)=delete; Handle& operator=(const Handle&)=delete;
};
void progress(void* func,double value) {
    auto obj=read<void*>(static_cast<char*>(func)+56); if(!obj) return;
    auto vt=read<void**>(obj);
    reinterpret_cast<void(*)(void*,const double*)>(vt[2])(obj,&value);
}
bool cancelled(void* func) {
    if(!func) return false;
    auto obj=read<void*>(static_cast<char*>(func)+56); if(!obj) return false;
    auto vt=read<void**>(obj); return reinterpret_cast<bool(*)(void*)>(vt[2])(obj);
}
struct RenderRange {
    bool valid=false;
    long long targetStart=0,targetDur=0,sourceStart=0,sourceDur=0;
    int width=0,height=0;
};
RenderRange readRange(char* frame,unsigned variant) {
    RenderRange range;
    if(variant!=0) return range;
    // Legacy 6.0.0.11707 keeps its AV stream/render request in the caller's
    // r13 allocation, saved by the native prologue at [rbp+0x121b0].
    char* info=read<char*>(frame+0x121b0);
    if(!info) return range;
    range.targetStart=read<long long>(info+0x150);
    range.targetDur=read<long long>(info+0x158);
    range.sourceStart=read<long long>(info+0x160);
    range.sourceDur=read<long long>(info+0x168);
    range.width=read<int>(info+0x170); range.height=read<int>(info+0x174);
    range.valid=range.targetStart>=0 && range.targetDur>0 && range.sourceStart>=0 && range.sourceDur>0
        && range.width>=16 && range.width<=32768 && range.height>=16 && range.height<=32768
        && range.sourceStart+range.sourceDur<=86400LL*1000000LL;
    return range;
}
bool render(const std::wstring& input,const std::wstring& output,void* prog,void* cancel,TaskStatus& status,const RenderRange& range) {
    auto python=absolute(setting(L"python",L"python.exe"));
    auto worker=absolute(setting(L"worker",L"blur_bridge\\worker.py"));
    std::wstring cmd=quote(python)+L" -u "+quote(worker)+L" --config "+quote(home()+L"\\blur_config.ini")+L" --input "+quote(input)+L" --output "+quote(output)+L" --mode "+status.mode;
    if(range.valid) cmd+=L" --target-start-us "+std::to_wstring(range.targetStart)+L" --target-duration-us "+std::to_wstring(range.targetDur)
        +L" --source-start-us "+std::to_wstring(range.sourceStart)+L" --source-duration-us "+std::to_wstring(range.sourceDur);
    SECURITY_ATTRIBUTES sa{sizeof(sa),nullptr,TRUE}; Handle rd,wr,job,process,thread,nullInput;
    if(!CreatePipe(&rd.h,&wr.h,&sa,0)) throw std::runtime_error("CreatePipe failed");
    SetHandleInformation(rd.h,HANDLE_FLAG_INHERIT,0);
    nullInput.h=CreateFileW(L"NUL",GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE,&sa,OPEN_EXISTING,0,nullptr);
    job.h=CreateJobObjectW(nullptr,nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit{}; limit.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if(!job.h || !SetInformationJobObject(job.h,JobObjectExtendedLimitInformation,&limit,sizeof(limit))) throw std::runtime_error("Job creation failed");
    STARTUPINFOW si{}; si.cb=sizeof(si); si.dwFlags=STARTF_USESTDHANDLES;
    si.hStdInput=nullInput.h; si.hStdOutput=wr.h; si.hStdError=wr.h;
    PROCESS_INFORMATION pi{};
    if(!CreateProcessW(python.c_str(),cmd.data(),nullptr,nullptr,TRUE,CREATE_NO_WINDOW|CREATE_SUSPENDED,nullptr,home().c_str(),&si,&pi)) throw std::runtime_error("Cannot start Python worker");
    process.h=pi.hProcess; thread.h=pi.hThread;
    if(!AssignProcessToJobObject(job.h,process.h)) { TerminateProcess(process.h,1); throw std::runtime_error("Cannot contain worker process tree"); }
    ResumeThread(thread.h); CloseHandle(wr.h); wr.h=nullptr;
    status.write("running",0);
    auto start=GetTickCount64(); auto timeout=std::stoull(setting(L"timeout_seconds",L"7200"))*1000;
    std::string pending; double last=-1;
    for(;;) {
        DWORD available=0; PeekNamedPipe(rd.h,nullptr,0,nullptr,&available,nullptr);
        if(available) {
            char buf[4096]; DWORD n=0;
            if(ReadFile(rd.h,buf,std::min<DWORD>(available,sizeof(buf)),&n,nullptr)) pending.append(buf,n);
            size_t end;
            while((end=pending.find('\n'))!=std::string::npos) {
                auto line=pending.substr(0,end); pending.erase(0,end+1);
                if(line.rfind("P ",0)==0) { double v=std::clamp(std::stod(line.substr(2))/100.0,0.0,1.0); if(v>last) {progress(prog,v);last=v;status.write("running",v*100,"",true);} }
                else if(line.rfind("MODE ",0)==0) {
                    auto reported=line.substr(5);
                    if(reported=="clip" || reported=="full") {status.mode.assign(reported.begin(),reported.end());status.write("running",status.percent);}
                    log(line);
                }
                else log(line);
            }
            if(pending.size()>65536) pending.clear();
        }
        if(cancelled(cancel)) { log("Task cancelled; terminating Blur process tree"); status.write("cancelled",status.percent); return false; }
        if(timeout && GetTickCount64()-start>timeout) {log("Task timed out");status.write("timeout",status.percent);return false;}
        if(WaitForSingleObject(process.h,0)==WAIT_OBJECT_0 && !available) break;
        Sleep(40);
    }
    DWORD code=1; GetExitCodeProcess(process.h,&code);
    if(code) {auto message="Worker failed, exit="+std::to_string(code)+". See blur_bridge.log";log(message);status.write("error",status.percent,message);return false;}
    progress(prog,1.0); status.write("completed",100); return true;
}
extern "C" __declspec(dllexport) bool Bridge(char* frame,unsigned variant) {
    TaskStatus status;
    try {
        log(std::string("Bridge entered, variant=")+std::to_string(variant));
        bool modern=variant==1;
        auto prog=frame+(modern?0x2110:0xc2a0);
        auto cancel=modern?frame+0x20d0:read<char*>(frame-0x68);
        if(!blurSelected()) {
            using Original=bool(*)(void*,void*,void*,void*,void*,bool,void*,void*);
            auto fn=reinterpret_cast<Original>(reinterpret_cast<char*>(GetModuleHandleW(L"videoeditor.dll"))+0x1403790);
            return modern?fn(frame-0x18,frame+0xa0,prog,cancel,frame+0x2380,false,frame+0x1bd0,frame+0x23e0)
                :fn(frame+0x90,frame-0x88,prog,cancel,read<void*>(frame+0xbf70),false,frame+0xc240,frame+0xc350);
        }
        auto input=stringAt(frame+(modern?0x2250:0xc1a0));
        auto output=stringAt(frame+(modern?0x1c30:0xbf50));
        auto range=readRange(frame,variant);
        auto mode=blurSetting(L"processing_mode",L"clip");
        if(mode!=L"clip" && mode!=L"full") throw std::runtime_error("processing_mode must be clip or full");
        if(!range.valid && !modern) throw std::runtime_error("Cannot read clip range from Jianying task");
        status.mode=range.valid?mode:L"full";
        log(std::string("Bridge task variant=")+(modern?"1":"0")+(range.valid?" range":" full-source"));
        // The host selects native two-pass mode to request an offline task.
        // Blur performs the complete effect once; later native passes copy it.
        if(read<int>(frame+0xb8)>read<int>(frame+0xbc)) {
            if(cancelled(cancel)) return false;
            if(!CopyFileW(input.c_str(),output.c_str(),FALSE)) throw std::runtime_error("Cannot publish cached Blur pass");
            progress(prog,1.0);
            *reinterpret_cast<int*>(frame+(modern?0x1bd0:0xc240))=0;
            return true;
        }
        status.write("starting",0);
        bool ok=render(input,output,prog,cancel,status,range);
        if(ok) *reinterpret_cast<int*>(frame+(modern?0x1bd0:0xc240))=0;
        return ok;
    } catch(const std::exception& e) {log(std::string("Bridge error: ")+e.what());status.write("error",status.percent,e.what());return false;}
}
