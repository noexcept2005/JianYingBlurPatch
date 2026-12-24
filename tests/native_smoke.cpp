#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>
#include <vector>
#include <iostream>
#include <cstring>
double last=-1; unsigned updates=0; bool abortTask=false;
void notify(void*, const double* value) {
    if(*value<last || *value<0 || *value>1) ExitProcess(12);
    last=*value; ++updates;
}
bool cancel(void*) {return abortTask && updates>1;}
void str(char* at, const std::string& s) {
    auto ptr=s.data(); auto len=s.size(); size_t cap=32768;
    memcpy(at,&ptr,8); memcpy(at+16,&len,8); memcpy(at+24,&cap,8);
}
int main(int argc,char** argv) {
    if(argc<4) return 2;
    auto dll=LoadLibraryW(L"JianyingBlurBridge.dll");
    if(!dll) return 3;
    auto bridge=(bool(*)(char*,unsigned))GetProcAddress(dll,"Bridge");
    if(!bridge) return 4;
    std::string input=argv[1],output=argv[2]; unsigned variant=std::stoul(argv[3]);
    abortTask=argc>4;
    std::vector<char> storage(0x14000);
    char* f=storage.data()+0x200;
    str(f+(variant?0x2250:0xc1a0),input); str(f+(variant?0x1c30:0xbf50),output);
    if(!variant) {
        // Synthetic legacy caller locals: target start/duration and source start/duration in microseconds.
        char* request=storage.data(); memcpy(f+0x121b0,&request,8);
        auto put=[&](size_t offset,auto value){memcpy(request+offset,&value,sizeof(value));};
        put(0x150,1000000LL); put(0x158,1500000LL); put(0x160,0LL); put(0x168,1500000LL);
        put(0x170,320); put(0x174,180);
    }
    void* progvt[5]={nullptr,nullptr,(void*)notify,nullptr,nullptr};
    void* cancelvt[5]={nullptr,nullptr,(void*)cancel,nullptr,nullptr};
    void* progobj=progvt; void* cancelobj=cancelvt;
    void* progptr=&progobj; void* cancelptr=&cancelobj;
    auto p=f+(variant?0x2110:0xc2a0); memcpy(p+56,&progptr,8);
    char cancelfn[64]={}; memcpy(cancelfn+56,&cancelptr,8);
    if(variant) memcpy(f+0x20d0,cancelfn,64);
    else {char* c=cancelfn; memcpy(f-0x68,&c,8);}
    bool result=bridge(f,variant);
    std::cout<<"variant="<<variant<<" ok="<<result<<" progress="<<last<<" updates="<<updates<<"\n";
    if(abortTask) return result?6:0;
    return result && last==1 && updates>=2?0:5;
}
