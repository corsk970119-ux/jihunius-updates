# -*- coding: utf-8 -*-
"""세척일보 · 한 판의 업체 순서를 지후니우스에서 ROOT MES로 적용한다."""
import ctypes, os, base64, re, time, queue, threading, json, unicodedata
from pathlib import Path
from collections import defaultdict, namedtuple
from ctypes import wintypes
from datetime import date, timedelta


ACCESSIBILITY = r"""using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using Accessibility;

public sealed class MesReadOnlyAccessibility {
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr hwnd, uint objectId, ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible result);
    [DllImport("oleacc.dll")]
    static extern int AccessibleChildren(IAccessible parent, int start, int count,
        [Out, MarshalAs(UnmanagedType.LPArray, SizeParamIndex=2, ArraySubType=UnmanagedType.Struct)] object[] children,
        out int obtained);
    [DllImport("oleacc.dll")] static extern int WindowFromAccessibleObject(IAccessible acc, out IntPtr hwnd);
    delegate bool EnumProc(IntPtr hwnd, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr hwnd);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder text, int count);

    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly HashSet<long> seen = new HashSet<long>();
    readonly List<object> retained = new List<object>();
    readonly HashSet<long> nativeHandles = new HashSet<long>();
    readonly Action<object> emit;
    int count, windows, propertyErrors, skippedChrome, deferredWindows;
    bool limited;
    static long washLeft, washRight;
    static HashSet<long> washScope;
    readonly Dictionary<long,int> headerCounts = new Dictionary<long,int>();
    MesReadOnlyAccessibility(Action<object> output) { emit=output; }
    bool AtLimit() {
        if (count>=120000 || clock.Elapsed.TotalSeconds>=300) { limited=true; return true; }
        return false;
    }
    static string Trim(object value, int maxLength=800) {
        string s=value==null ? "" : Convert.ToString(value);
        return s.Length>maxLength ? s.Substring(0,maxLength)+" [truncated]" : s;
    }
    object Read(Func<object> getter) {
        try { return getter(); } catch { propertyErrors++; return null; }
    }
    static string RoleName(int role) {
        switch(role) {
            case 9:return "MSAA.Window"; case 10:return "MSAA.Client";
            case 24:return "MSAA.Table"; case 25:return "MSAA.ColumnHeader";
            case 26:return "MSAA.RowHeader"; case 27:return "MSAA.Column";
            case 28:return "MSAA.Row"; case 29:return "MSAA.Cell";
            case 33:return "MSAA.List"; case 34:return "MSAA.ListItem";
            case 41:return "MSAA.StaticText"; case 42:return "MSAA.Text";
            case 43:return "MSAA.PushButton"; case 44:return "MSAA.CheckBox";
            case 45:return "MSAA.RadioButton"; case 46:return "MSAA.ComboBox";
            default:return "MSAA.Role"+role;
        }
    }
    void Walk(IAccessible acc, int child, int parent, int depth, IntPtr hwnd) {
        if(acc==null || AtLimit())return;
        if(depth>32) { limited=true; return; }
        object roleObject=Read(delegate { return acc.get_accRole(child); });
        int role=0;
        try {if(roleObject!=null)role=Convert.ToInt32(roleObject);}catch{}
        if(role==24 && washLeft!=0 && washRight!=0 && hwnd.ToInt64()!=washLeft && hwnd.ToInt64()!=washRight)return;
        // Skip standard title bars, scroll bars and grips; keep application menus.
        if(role==1 || role==3 || role==4) {skippedChrome++;return;}
        // Read native child windows from their own handles, avoiding repeated deep trees.
        if(role==9 && child==0) {
            IntPtr owner;
            if(WindowFromAccessibleObject(acc,out owner)>=0 && owner!=hwnd && nativeHandles.Contains(owner.ToInt64())) {
                deferredWindows++;
                emit(new Dictionary<string,object>{{"kind","native_reference"},{"parent",parent},{"handle",owner.ToInt64()}});
                return;
            }
        }
        if(child==0) {
            IntPtr identity=Marshal.GetIUnknownForObject(acc);
            bool fresh;
            try { fresh=seen.Add(identity.ToInt64()); }
            finally { Marshal.Release(identity); }
            if(!fresh)return;
            retained.Add(acc);
        }
        int id=count++;
        object stateObject=Read(delegate { return acc.get_accState(child); });
        int state=0;
        bool stateKnown=stateObject!=null;
        if(stateKnown) {
            try { state=Convert.ToInt32(stateObject); } catch {stateKnown=false;}
        }
        // Missing state is treated conservatively: do not read potentially secret text.
        bool secret=!stateKnown || (state & 0x20000000)!=0;
        var row=new Dictionary<string,object>();
        row["kind"]="element";row["engine"]="MSAA";row["id"]=id;row["parent"]=parent;row["depth"]=depth;
        row["handle"]=hwnd.ToInt64();row["child_id"]=child;row["role"]=role;row["type"]=RoleName(role);
        row["state"]=state;row["state_known"]=stateKnown;row["password"]=secret;
        row["enabled"]=(state & 1)==0;row["offscreen"]=(state & 0x18000)!=0;
        row["patterns"]=new string[0];row["name"]="";
        if(!secret) {
            if(role!=29)row["name"]=Trim(Read(delegate {return acc.get_accName(child);}));
            if(role==47 || role==42)
                row["description"]=Trim(Read(delegate {return acc.get_accDescription(child);}),96);
            if(role==24)headerCounts[hwnd.ToInt64()]=0;
            if(role==25 && headerCounts.ContainsKey(hwnd.ToInt64()))headerCounts[hwnd.ToInt64()]++;
            if((string)row["name"]=="데이터 패널" && headerCounts.ContainsKey(hwnd.ToInt64()) &&
                headerCounts[hwnd.ToInt64()]>6 && hwnd.ToInt64()!=washLeft && hwnd.ToInt64()!=washRight)return;
            // Read actual cell values only, skipping redundant grid summaries.
            if(role!=28 && role!=25 && role!=24)
                row["value"]=Trim(Read(delegate {return acc.get_accValue(child);}));

            if(!secret) {

                try {
                    int x,y,w,h;acc.accLocation(out x,out y,out w,out h,child);
                    row["bounds"]=new int[]{x,y,w,h};
                } catch {propertyErrors++;}
            }
            row["selected"]=(state & 2)!=0;
        }
        int total=0;
        if(!secret && child==0 && role!=29 && role!=25) {
            object value=Read(delegate {return acc.accChildCount;});
            if(value!=null)try {total=Math.Max(0,Convert.ToInt32(value));}catch{}
        }
        row["child_count"]=total;
        emit(row);
        if(secret || child!=0 || total==0 || AtLimit())return;
        if(depth>=32) {limited=true;return;}
        for(int start=0;start<total;start+=32) {
            if(AtLimit())return;
            int size=Math.Min(32,total-start);
            object[] children=new object[size];int obtained=0;int hr;
            try {hr=AccessibleChildren(acc,start,size,children,out obtained);}
            catch(Exception error) {emit(new Dictionary<string,object>{{"kind","element_error"},{"id",id},{"error",Trim(error.Message)}});return;}
            if(hr<0) {emit(new Dictionary<string,object>{{"kind","element_error"},{"id",id},{"hresult",hr}});return;}
            if(obtained<=0)return;
            for(int index=0;index<Math.Min(obtained,size);index++) {
                if(AtLimit())return;
                object item=children[index];
                IAccessible objectChild=item as IAccessible;
                if(objectChild!=null) {Walk(objectChild,0,id,depth+1,hwnd);continue;}
                if(item is int) {
                    int childId=(int)item;
                    if(childId<=0)continue;
                    IAccessible expanded=Read(delegate {return acc.get_accChild(childId);}) as IAccessible;
                    if(expanded!=null)Walk(expanded,0,id,depth+1,hwnd);
                    else Walk(acc,childId,id,depth+1,hwnd);
                }
            }
        }
    }
    void Window(IntPtr hwnd, uint expectedPid) {
        uint pid;GetWindowThreadProcessId(hwnd,out pid);
        if(pid!=expectedPid || AtLimit())return;
        windows++;
        StringBuilder klass=new StringBuilder(256);GetClassName(hwnd,klass,klass.Capacity);
        Guid iid=new Guid("618736E0-3C3D-11CF-810C-00AA00389B71");
        IAccessible acc=null;
        int hr=AccessibleObjectFromWindow(hwnd,0xFFFFFFFC,ref iid,out acc);
        emit(new Dictionary<string,object>{{"kind","native_window"},{"handle",hwnd.ToInt64()},
            {"native_parent",GetParent(hwnd).ToInt64()},{"class",klass.ToString()},{"hresult",hr},{"accessible",acc!=null}});
        if(hr>=0 && acc!=null)Walk(acc,0,-1,0,hwnd);
    }
    public static void Dump(long handle, int expectedPid, Action<object> output) {
        var reader=new MesReadOnlyAccessibility(output);
        IntPtr hwnd=new IntPtr(handle);uint pid;
        GetWindowThreadProcessId(hwnd,out pid);
        if(!IsWindow(hwnd) || pid!=(uint)expectedPid)throw new InvalidOperationException("Selected window changed. Refresh the window list.");
        var handles=new List<IntPtr>();handles.Add(hwnd);
        EnumProc callback=delegate(IntPtr child,IntPtr data) {
            if(handles.Count>=512) {reader.limited=true;return false;}
            uint owner;GetWindowThreadProcessId(child,out owner);
            if(owner==pid && IsWindowVisible(child))handles.Add(child);
            return true;
        };
        EnumChildWindows(hwnd,callback,IntPtr.Zero);
        foreach(IntPtr target in handles)reader.nativeHandles.Add(target.ToInt64());
        output(new Dictionary<string,object>{{"kind","start"},{"engine","MSAA"},{"read_only",true},{"pid",pid}});
        foreach(IntPtr target in handles) {
            if(reader.AtLimit())break;
            if(washScope!=null && !washScope.Contains(target.ToInt64()))continue;
            try {reader.Window(target,pid);}
            catch(Exception error) {output(new Dictionary<string,object>{{"kind","window_error"},{"handle",target.ToInt64()},{"error",Trim(error.Message)}});}
        }
        output(new Dictionary<string,object>{{"kind","finish"},{"engine","MSAA"},{"elements",reader.count},
            {"windows_read",reader.windows},{"windows_found",handles.Count},{"property_errors",reader.propertyErrors},
            {"skipped_chrome",reader.skippedChrome},{"deferred_windows",reader.deferredWindows},
            {"limited",reader.limited},{"seconds",reader.clock.Elapsed.TotalSeconds}});
        GC.KeepAlive(callback);GC.KeepAlive(reader.retained);
    }
}
"""

def visible_windows():
    if os.name != 'nt':
        return []
    user = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumWindows.restype = wintypes.BOOL
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsWindowVisible.restype = wintypes.BOOL
    user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user.GetWindowTextLengthW.restype = ctypes.c_int
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowTextW.restype = ctypes.c_int
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetClassNameW.restype = ctypes.c_int
    result = []
    @callback_type
    def visit(handle, _):
        if not user.IsWindowVisible(handle):
            return True
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        if pid.value == os.getpid():
            return True
        length = min(user.GetWindowTextLengthW(handle), 4096)
        if not length:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user.GetWindowTextW(handle, title, len(title))
        if title.value!='ROOT MES':return True
        klass = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(handle, klass, len(klass))
        result.append({'handle':int(handle), 'pid':pid.value, 'title':title.value, 'class':klass.value})
        return True
    if not user.EnumWindows(visit, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return sorted(result, key=lambda w: w['title'].casefold())

def check_capture(report):
    finishes = [r for r in report['records'] if r.get('kind') == 'finish']
    if (report.get('interrupted') or report.get('powershell_error') or report.get('partial_line')
            or report.get('exit_code') != 0 or not finishes or finishes[-1].get('limited')
            or any(r.get('kind') in ('fatal','window_error','element_error') for r in report['records'])):
        raise RuntimeError('MES 화면을 온전히 읽지 못했습니다. 세척일보 탭과 두 표를 확인해 주세요.')

class Stopped(Exception):
    pass

class FocusLost(Exception):
    """마우스를 누르기 전에만 다시 시도할 수 있는 포커스 변화."""


class DropInterrupted(Exception):
    """누른 뒤 창이 바뀌면 버튼을 놓고 실제 반영 결과만 확인한다."""



def visual_row(grid,pixel):
    """화면 좌표는 그때 읽은 MES 표에서 구한다. 행 머리의 ▶와 숫자 칸 배경을 대조한다."""
    arrows=set()
    highlighted=set()
    left=grid.bounds[0]
    for i,r in enumerate(grid.rows):
        if not r.rect:continue
        x,y,w,h=r.rect
        mid=y+h//2
        if h<10:continue
        # 번호/거래처 칸은 포커스를 받으면 흰색이다. 그 뒤 숫자 칸들을 본다.
        colored=0
        for cx,cy,cw,ch in grid.columns[1:]:
            hits=0
            for dx in (.16,.36,.52):
                for dy in (.22,.50,.76):
                    red,green,blue=pixel(cx+int(cw*dx),y+int(h*dy))
                    if green>=193 and blue>=208 and blue-red>=14 and green-red>=6 and abs(green-blue)<30:
                        hits+=1
            if hits>=5:colored+=1
        if colored>=2:highlighted.add(i)
        # 행 번호 왼쪽의 작은 오른쪽 방향 삼각형. 숫자·격자선과 구분하기 위해 바깥 여백도 확인한다.
        if x-left<12:continue
        scale=h/21.0
        def dark(a,b):
            red,green,blue=pixel(a,b)
            return max(red,green,blue)<185 and max(red,green,blue)-min(red,green,blue)<50
        def triangle(px,py):
            def sample(dx,dy):return dark(px+round(dx*scale),py+round(dy*scale))
            if not sample(0,0) or not sample(2,0):return False
            inside=((0,-2),(0,-1),(0,1),(0,2),(1,-1),(1,1),(1,0))
            exterior=((-2,-2),(-2,0),(-2,2),(0,5),(0,-5),(3,-3),(3,3),(5,0))
            return sum(sample(*p) for p in inside)>=6 and sum(sample(*p) for p in exterior)<=1
        if any(triangle(px,py) for px in range(left+max(2,int(5*scale)),min(x-2,left+int(13*scale)+1))
               for py in (mid,mid-1,mid+1)):
            arrows.add(i)
    if len(arrows)==1 and (not highlighted or highlighted==arrows):
        return next(iter(arrows))
    if len(highlighted)==1 and not arrows:
        return next(iter(highlighted))
    return None


def live_row(api,grid):
    """상단 표의 보이는 부분을 한 번에 복사한다. 파일로 저장하거나 외부로 보내지 않는다."""
    if os.name!='nt':return None
    if api.u.GetForegroundWindow()!=api.target['handle']:raise FocusLost()
    rows=[r.rect for r in grid.rows if r.rect]
    if not rows:return None
    x0,y0,tw,th=grid.bounds
    top=min(y for x,y,w,h in rows)
    width=min(tw,max(x+w for x,y,w,h in grid.columns)-x0)
    height=max(y+h for x,y,w,h in rows)-top
    if width<20 or height<10 or width*height>5000000:return None
    for x in (x0+7,x0+width-8):
        for y in (top+3,top+height-4):
            if api.u.WindowFromPoint(wintypes.POINT(x,y))!=grid.handle:return None
    user=api.u
    gdi=ctypes.WinDLL('gdi32',use_last_error=True)
    H=ctypes.c_void_p
    I=ctypes.c_int
    D=ctypes.c_uint32
    for dll,name,types,out in (
            (user,'GetDC',[H],H),(user,'ReleaseDC',[H,H],I),
            (gdi,'CreateCompatibleDC',[H],H),(gdi,'CreateDIBSection',[H,H,D,ctypes.POINTER(H),H,D],H),
            (gdi,'SelectObject',[H,H],H),(gdi,'BitBlt',[H,I,I,I,I,H,I,I,D],I),
            (gdi,'DeleteDC',[H],I),(gdi,'DeleteObject',[H],I),(gdi,'GdiFlush',[],I)):
        f=getattr(dll,name)
        f.argtypes=types
        f.restype=out
    screen=user.GetDC(None)
    if not screen:return None
    dc=bitmap=old=None
    try:
        dc=gdi.CreateCompatibleDC(screen)
        if not dc:return None
        header=(D*10)(40,width,(-height)&0xffffffff,1|(32<<16),0,0,0,0,0,0)
        bits=H()
        bitmap=gdi.CreateDIBSection(screen,ctypes.byref(header),0,ctypes.byref(bits),None,0)
        if not bitmap or not bits.value:return None
        old=gdi.SelectObject(dc,bitmap)
        if not old or old==H(-1).value:return None
        if not gdi.BitBlt(dc,0,0,width,height,screen,x0,top,0x00CC0020):return None
        gdi.GdiFlush()
        if user.GetForegroundWindow()!=api.target['handle']:raise FocusLost()
        pixels=(D*(width*height)).from_address(bits.value)
        def pixel(x,y):
            if not (x0<=x<x0+width and top<=y<top+height):return (255,255,255)
            color=pixels[(y-top)*width+(x-x0)]
            return ((color>>16)&255,(color>>8)&255,color&255)
        return visual_row(grid,pixel)
    finally:
        if old and old!=H(-1).value:gdi.SelectObject(dc,old)
        if bitmap:gdi.DeleteObject(bitmap)
        if dc:gdi.DeleteDC(dc)
        user.ReleaseDC(None,screen)



class WindowsClicks:
    def active_row(self,grid):
        return live_row(self,grid)

    def __init__(self, target):
        self.target = target
        self.stop = threading.Event()
        self.u = ctypes.WinDLL('user32',use_last_error=True)
        u=self.u
        specs = {
            'PeekMessageW':([ctypes.POINTER(wintypes.MSG),wintypes.HWND,wintypes.UINT,wintypes.UINT,wintypes.UINT],wintypes.BOOL),
            'ShowWindowAsync':([wintypes.HWND,ctypes.c_int],wintypes.BOOL),
            'SetWindowPos':([wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT],wintypes.BOOL),
            'AttachThreadInput':([wintypes.DWORD,wintypes.DWORD,wintypes.BOOL],wintypes.BOOL),
            'IsWindow':([wintypes.HWND],wintypes.BOOL),
            'IsWindowVisible':([wintypes.HWND],wintypes.BOOL),
            'IsWindowEnabled':([wintypes.HWND],wintypes.BOOL),
            'IsIconic':([wintypes.HWND],wintypes.BOOL),
            'GetAncestor':([wintypes.HWND,wintypes.UINT],wintypes.HWND),
            'IsChild':([wintypes.HWND,wintypes.HWND],wintypes.BOOL),
            'GetWindowLongW':([wintypes.HWND,ctypes.c_int],ctypes.c_long),
            'ScreenToClient':([wintypes.HWND,ctypes.POINTER(wintypes.POINT)],wintypes.BOOL),
            'ChildWindowFromPointEx':([wintypes.HWND,wintypes.POINT,wintypes.UINT],wintypes.HWND),
            'GetParent':([wintypes.HWND],wintypes.HWND),
            'GetForegroundWindow':([],wintypes.HWND),
            'SetForegroundWindow':([wintypes.HWND],wintypes.BOOL),
            'GetWindowThreadProcessId':([wintypes.HWND,ctypes.POINTER(wintypes.DWORD)],wintypes.DWORD),
            'GetWindowRect':([wintypes.HWND,ctypes.POINTER(wintypes.RECT)],wintypes.BOOL),
            'GetCursorPos':([ctypes.POINTER(wintypes.POINT)],wintypes.BOOL),
            'SetCursorPos':([ctypes.c_int,ctypes.c_int],wintypes.BOOL),
            'WindowFromPoint':([wintypes.POINT],wintypes.HWND),
            'GetWindowTextW':([wintypes.HWND,wintypes.LPWSTR,ctypes.c_int],ctypes.c_int),
            'GetClassNameW':([wintypes.HWND,wintypes.LPWSTR,ctypes.c_int],ctypes.c_int),
            'GetAsyncKeyState':([ctypes.c_int],ctypes.c_short),
            'GetSystemMetrics':([ctypes.c_int],ctypes.c_int),
        }
        for name,(args,result) in specs.items():
            fn=getattr(u,name);fn.argtypes=args;fn.restype=result
        class Mouse(ctypes.Structure):
            _fields_=[('dx',ctypes.c_int32),('dy',ctypes.c_int32),('data',ctypes.c_uint32),
                      ('flags',ctypes.c_uint32),('time',ctypes.c_uint32),('extra',ctypes.c_size_t)]
        class Payload(ctypes.Union):
            _fields_=[('mi',Mouse)]
        class Input(ctypes.Structure):
            _fields_=[('type',ctypes.c_uint32),('payload',Payload)]
        self.Input=Input
        u.SendInput.argtypes=[wintypes.UINT,ctypes.POINTER(Input),ctypes.c_int];u.SendInput.restype=wintypes.UINT

    def verify(self, handle):
        u=self.u;root=self.target['handle'];pid=wintypes.DWORD()
        u.GetWindowThreadProcessId(handle,ctypes.byref(pid))
        if (not u.IsWindow(handle) or pid.value!=self.target['pid'] or u.GetAncestor(handle,2)!=root
                or u.IsIconic(root) or not u.IsWindowVisible(handle) or not u.IsWindowEnabled(handle)
                or not u.IsWindowEnabled(root)):
            raise RuntimeError('MES 창 또는 버튼 상태가 달라졌습니다. 최소화·팝업 상태를 확인해 주세요.')

    def rect(self, handle):
        r=wintypes.RECT()
        if not self.u.GetWindowRect(handle,ctypes.byref(r)) or r.right<=r.left or r.bottom<=r.top:
            raise RuntimeError('버튼 위치를 확인하지 못했습니다.')
        return r

    def drop_kind(self,grid,point,hit):
        """마우스를 누른 뒤 등장하는 MES 드래그 표시와 다른 창을 구별한다."""
        if hit==grid:return '표'
        if not hit:return None
        u=self.u
        root=self.target['handle']
        pid=wintypes.DWORD()
        u.GetWindowThreadProcessId(hit,ctypes.byref(pid))
        if pid.value!=self.target['pid'] or not u.IsWindowEnabled(root):return None
        if u.IsChild(grid,hit):return '표 내부'
        # 떠 있는 표시 뒤에 같은 거래처 표가 있는지 최상위 창부터 다시 찾는다.
        parent=root
        for _ in range(32):
            loc=wintypes.POINT(*point)
            if not u.ScreenToClient(parent,ctypes.byref(loc)):return None
            child=u.ChildWindowFromPointEx(parent,loc,7)
            if not child or child==parent:return None
            if child==grid:break
            parent=child
        else:return None
        style=u.GetWindowLongW(hit,-20)
        klass=ctypes.create_unicode_buffer(256)
        u.GetClassNameW(hit,klass,len(klass))
        if (style&(0x08000000|0x00080000|0x20) or
                any(k in klass.value.lower() for k in ('drag','tooltip','drophelper'))):
            return 'MES 드래그 표시'
        return None


    def request_front(self):
        """버튼을 누른 직후 그 창의 권한으로 우선 앞으로 전환한다."""
        u=self.u
        root=self.target['handle']
        pid=wintypes.DWORD()
        u.GetWindowThreadProcessId(root,ctypes.byref(pid))
        name=ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(root,name,len(name))
        if not u.IsWindow(root) or pid.value!=self.target['pid'] or name.value!=self.target.get('title') or name.value not in ('ROOT MES','현장관리'):
            raise RuntimeError('처음 선택한 작업 창이 닫혔거나 바뀌었습니다.')
        if not u.IsWindowEnabled(root):
            raise RuntimeError('작업 창에서 답을 기다리는 창을 먼저 확인해 주세요.')
        if u.IsIconic(root):
            u.ShowWindowAsync(root,9)
        if u.GetForegroundWindow()!=root:
            u.SetForegroundWindow(root)

    def activate(self):
        """동일한 프로세스와 창만 복원한다. 팝업을 닫거나 키를 보내지 않는다."""
        u=self.u
        root=self.target['handle']
        for turn in range(4):
            self.request_front()
            if turn and not u.IsIconic(root) and u.GetForegroundWindow()!=root:
                # 크기, 위치, 항상 위 설정은 그대로 두고 Z 순서를 복구한다.
                u.SetWindowPos(root,0,0,0,0,0,0x0001|0x0002|0x0200|0x4000)
                u.SetForegroundWindow(root)
            if turn==2 and u.GetForegroundWindow()!=root:
                # 입력을 받는 창이 바뀐 경우 현재 스레드와 잠시 연결한 뒤 반드시 해제.
                fg=u.GetForegroundWindow()
                thread=u.GetWindowThreadProcessId(fg,None) if fg else 0
                msg=wintypes.MSG()
                u.PeekMessageW(ctypes.byref(msg),None,0,0,0)
                mine=ctypes.c_uint32(ctypes.windll.kernel32.GetCurrentThreadId()).value
                if thread and thread!=mine and u.AttachThreadInput(mine,thread,True):
                    try:
                        u.SetForegroundWindow(root)
                    finally:
                        u.AttachThreadInput(mine,thread,False)
            for _ in range((4,7,12,16)[turn]):
                if u.GetAsyncKeyState(0x78)&0x8000 or self.stop.is_set():raise Stopped('F9 중지')
                if u.GetForegroundWindow()==root and not u.IsIconic(root):
                    self.verify(root)
                    return
                self.stop.wait(.022)
        raise RuntimeError('작업 창을 앞으로 가져오지 못했습니다. 팝업과 두 프로그램의 실행 권한을 확인해 주세요.')


    def click_handle(self, handle, static=False, selection=None):
        if self.u.GetForegroundWindow()!=self.target["handle"]:raise FocusLost()
        self.verify(handle);u=self.u;root=self.target['handle']
        if u.GetAsyncKeyState(0x78)&0x8000:raise Stopped('F9 중지')
        if u.GetForegroundWindow()!=root:
            raise FocusLost()
        if any(u.GetAsyncKeyState(k)&0x8000 for k in (1,2,16,17,18,91,92)):
            raise RuntimeError('마우스 버튼 또는 보조 키가 눌려 있어 중단했습니다.')
        r=self.rect(handle);x=(r.left+r.right)//2;y=(r.top+r.bottom)//2
        if selection is not None:
            bx,by,bw,bh=selection
            if bw<=0 or bh<=0 or not(r.left<=bx and bx+bw<=r.right and r.top<=by and by+bh<=r.bottom):
                raise RuntimeError('MES 탭 위치가 현재 창 범위와 맞지 않습니다.')
            x=round(bx+bw/2);y=round(by+bh/2)
        hit=u.WindowFromPoint(wintypes.POINT(x,y))
        allowed=hit==handle or (static and hit==u.GetParent(handle))
        if not allowed:
            raise RuntimeError('버튼이 다른 창에 가려져 있어 중단했습니다.')
        left=u.GetSystemMetrics(76);top=u.GetSystemMetrics(77);w=u.GetSystemMetrics(78);h=u.GetSystemMetrics(79)
        if not(left<=x<left+w and top<=y<top+h) or w<=1 or h<=1:
            raise RuntimeError('버튼이 모니터 표시 범위 밖에 있습니다.')
        items=(self.Input*3)()
        for item in items:item.type=0
        items[0].payload.mi.dx=round((x-left)*65535/(w-1))
        items[0].payload.mi.dy=round((y-top)*65535/(h-1))
        items[0].payload.mi.flags=0x8000|0x4000|0x0001
        items[1].payload.mi.flags=0x0002;items[2].payload.mi.flags=0x0004
        if u.GetForegroundWindow()!=root:raise FocusLost()
        if u.SendInput(3,items,ctypes.sizeof(self.Input))!=3:
            # Release only; never retry a potentially completed click.
            release=self.Input();release.payload.mi.flags=0x0004
            u.SendInput(1,ctypes.byref(release),ctypes.sizeof(self.Input))
            raise RuntimeError('Windows가 클릭 입력을 완료하지 못했습니다. 자동 재시도하지 않습니다.')

    def scroll_grid(self,handle,direction):
        if direction not in (-1,1):raise ValueError('스크롤 방향 오류')
        if self.u.GetForegroundWindow()!=self.target["handle"]:raise FocusLost()
        self.verify(handle);u=self.u
        if u.GetAsyncKeyState(0x78)&0x8000:raise Stopped('F9 중지')
        if u.GetForegroundWindow()!=self.target['handle']:
            raise FocusLost()
        if any(u.GetAsyncKeyState(k)&0x8000 for k in (1,2,16,17,18,91,92)):
            raise RuntimeError('키 또는 마우스 버튼이 눌려 있어 스크롤을 중단했습니다.')
        r=self.rect(handle);x=(r.left+r.right)//2;y=(r.top+r.bottom)//2
        hit=u.WindowFromPoint(wintypes.POINT(x,y));ancestors=set()
        while hit and hit not in ancestors and hit!=handle:
            ancestors.add(hit);hit=u.GetParent(hit)
        if hit!=handle:raise RuntimeError('표가 다른 창에 가려져 있어 스크롤을 중단했습니다.')
        left=u.GetSystemMetrics(76);top=u.GetSystemMetrics(77);w=u.GetSystemMetrics(78);h=u.GetSystemMetrics(79)
        if w<=1 or h<=1 or not(left<=x<left+w and top<=y<top+h):raise RuntimeError('표가 모니터 밖에 있습니다.')
        items=(self.Input*2)()
        items[0].payload.mi.dx=round((x-left)*65535/(w-1));items[0].payload.mi.dy=round((y-top)*65535/(h-1))
        items[0].payload.mi.flags=0x8000|0x4000|1
        items[1].payload.mi.flags=0x0800;items[1].payload.mi.data=(direction*120)&0xffffffff
        if u.GetForegroundWindow()!=self.target["handle"]:raise FocusLost()
        if u.SendInput(2,items,ctypes.sizeof(self.Input))!=2:
            raise RuntimeError('Windows가 스크롤 입력을 완료하지 못했습니다.')


class WashReader:
    """Reusable STA reader. Capture live controls for every request."""
    def __init__(self):
        import tempfile, subprocess, threading

        self.tmp = tempfile.TemporaryDirectory(prefix='jihuni_wash_')
        self.process = None
        self.lines = queue.Queue()
        self.table_handles=(0,0)
        self.scope=self.next_scope=()
        self.requests = 0
        self.elapsed = 0
        try:
            source = ACCESSIBILITY
            pos=source.rfind('}')
            source=source[:pos]+'''public static string Snapshot(long handle, int pid, long left, long right, string scope) {
                washLeft=left;washRight=right;
                washScope=null;
                if(!String.IsNullOrEmpty(scope) && left!=0 && right!=0) {
                    washScope=new HashSet<long>();
                    washScope.Add(left); washScope.Add(right);
                    foreach(string value in scope.Split(','))washScope.Add(Int64.Parse(value));
                }
                List<object> records = new List<object>();
                Dump(handle, pid, records.Add);
                var serializer = new System.Web.Script.Serialization.JavaScriptSerializer();
                serializer.MaxJsonLength = 67108864;
                return serializer.Serialize(records);
            }
            '''+source[pos:]
            directory = Path(self.tmp.name)
            (directory/'reader.cs').write_text(source,encoding='utf-8-sig')
            script = r'''
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
try {
 Add-Type -AssemblyName Accessibility
 $source=[System.IO.File]::ReadAllText($env:JIHUNI_READER_SOURCE)
 Add-Type -TypeDefinition $source -Language CSharp -ReferencedAssemblies @([Accessibility.IAccessible].Assembly.Location,'System.dll','System.Core.dll','System.Web.Extensions.dll')
 [Console]::WriteLine('{"kind":"ready"}')
 $snapshotCount=0
 while ($null -ne ($line=[Console]::ReadLine())) {
  try {
   $request=$line | ConvertFrom-Json
   [Console]::WriteLine([MesReadOnlyAccessibility]::Snapshot([long]$request.handle,[int]$request.pid,[long]$request.left,[long]$request.right,[string]$request.scope))
  } catch { [Console]::WriteLine((@{kind='fatal';error=$_.Exception.ToString()} | ConvertTo-Json -Compress)) }
  [Console]::WriteLine('{"kind":"request_done"}')
  [Console]::Out.Flush()
  $snapshotCount+=1
  if (($snapshotCount % 12) -eq 0) { [GC]::Collect() }
 }
} catch { [Console]::WriteLine((@{kind='fatal';error=$_.Exception.ToString()} | ConvertTo-Json -Compress)) }
'''
            (directory/'reader.ps1').write_text(script,encoding='utf-8-sig')
            powershell=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
            env=os.environ.copy();env['JIHUNI_READER_SOURCE']=str(directory/'reader.cs')
            self.errors=(directory/'errors.txt').open('wb')
            self.process=subprocess.Popen([str(powershell),'-NoLogo','-NoProfile','-NonInteractive','-STA','-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode('ascii')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.errors,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            def drain():
                try:
                    for line in self.process.stdout:self.lines.put(line)
                finally:self.lines.put(None)
            self.thread=threading.Thread(target=drain,daemon=True);self.thread.start()
            self.ready=False
        except Exception:
            self.close();raise

    def record(self,stop,deadline):
        import json
        while True:
            if stop.is_set():raise RuntimeError('사용자 중지')
            if time.monotonic()>deadline:raise RuntimeError('화면 판독 제한 시간을 초과했습니다.')
            try:line=self.lines.get(timeout=.05)
            except queue.Empty:continue
            if line is None:raise RuntimeError('화면 판독기가 종료되었습니다.')
            try:return json.loads(line.decode('utf-8-sig'))
            except (ValueError,UnicodeError):raise RuntimeError('화면 판독 응답이 올바르지 않습니다.')

    def restrict_tables(self,handles):
        self.table_handles=tuple(handles)
        if not all(handles):
            self.scope=()
            self.next_scope=()
        else:
            self.scope=self.next_scope

    def window_scope(self,report):
        # 최초 정상 화면에서 직접 확인한 탭과 생산일 컨트롤, 좌우 두 표의 창만 다시 읽는다.
        try:
            tab=get_tab(report)
            if not tab.get('selected'):return ()
            items=report['records']
            left=production_anchor(report,tab)
            if not left.get('handle'):return ()
            if self.table_handles[0] and left['handle']!=self.table_handles[0]:return ()
            fields=list(date_fields(items,left,tab))
            if not any(node_day(n) for n in fields):return ()
            return tuple(sorted({tab['handle']}|{n['handle'] for n in fields}))
        except (KeyError,TypeError,ValueError,RuntimeError):
            return ()


    def capture(self,target,label,stop):
        import json
        start=time.monotonic();deadline=start+45
        if not self.ready:
            ready=self.record(stop,deadline)
            if ready.get('kind')!='ready':raise RuntimeError('화면 판독기 초기화 실패: '+str(ready.get('error','')))
            self.ready=True
        self.process.stdin.write((json.dumps({'handle':int(target['handle']),'pid':int(target['pid']),'left':self.table_handles[0],'right':self.table_handles[1],'scope':','.join(map(str,self.scope))})+'\n').encode('ascii'))
        self.process.stdin.flush()
        report={'target':dict(target),'label':label,'read_only':True,'exit_code':0,'records':[]}
        while True:
            record=self.record(stop,deadline)
            if isinstance(record,list):report['records'].extend(record)
            elif record.get('kind')=='request_done':break
            else:report['records'].append(record)
        try:check_capture(report)
        except RuntimeError:
            if not self.scope:raise
            self.scope=()
            return self.capture(target,label,stop)
        if self.scope:
            # 컨트롤을 다시 만든 화면은 예전 핸들을 버리고 한 번 넓게 재판독한다.
            if not self.window_scope(report):
                self.scope=()
                return self.capture(target,label,stop)
        elif not self.table_handles[0]:
            self.next_scope=self.window_scope(report)
        report['capture_seconds']=round(time.monotonic()-start,3);report['capture_mode']=target.get('mode','full')
        self.requests+=1;self.elapsed+=time.monotonic()-start
        return report

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:self.process.kill()
            self.process.wait(timeout=5)
            if getattr(self,'thread',None):self.thread.join(timeout=2)
            self.process.stdin.close();self.process.stdout.close()
        if getattr(self,'errors',None):self.errors.close()
        self.tmp.cleanup()


def in_start_cell(actual, target, cell):
    """이름 칸 내부에서만 Windows의 작은 좌표 차이를 허용한다."""
    if not cell:
        return actual == tuple(target)
    x, y, w, h = cell
    return (abs(actual[0]-target[0]) <= 3 and abs(actual[1]-target[1]) <= min(3, h//6)
            and all(x+2 <= px < x+w-2 and y+2 <= py < y+h-2 for px, py in (actual, target)))


class Pointer:
    def __init__(self, api, sleep=time.sleep, clock=time.monotonic):
        from ctypes import wintypes
        self.api = api
        self.u = u = api.u
        self.root = api.target['handle']
        self.sleep = sleep
        self.clock = clock
        self.wintypes = wintypes
        self.trace = ''          # 마지막 모양 확인 내용(오류 기록용)
        self.presses = 0
        self.press_cell = None
        self.press_bounds = None
        self.last_press = None
        self.stop = threading.Event()
        self.holding = False     # 지금 버튼을 누르고 있는지

        class CursorInfo(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('flags', wintypes.DWORD),
                        ('hCursor', ctypes.c_void_p), ('ptScreenPos', wintypes.POINT)]
        self.CursorInfo = CursorInfo
        u.GetCursorInfo.argtypes = [ctypes.POINTER(CursorInfo)]
        u.GetCursorInfo.restype = wintypes.BOOL
        u.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.LoadCursorW.restype = ctypes.c_void_p
        u.GetDoubleClickTime.argtypes = []
        u.GetDoubleClickTime.restype = wintypes.UINT
        self.arrow = u.LoadCursorW(None, 32512)                                   # 평소 화살표
        self.busy_shapes = {u.LoadCursorW(None, 32514), u.LoadCursorW(None, 32650)}   # 모래시계류
        self.double_click = max(0.2, u.GetDoubleClickTime() / 1000.0) + 0.08
        # 마우스 좌우 버튼을 바꿔 쓰는 PC에서는 주 버튼이 오른쪽 물리 버튼입니다.
        self.press_flag, self.release_flag = (0x0008, 0x0010) if u.GetSystemMetrics(23) else (0x0002, 0x0004)
        self.home = self.position()

    def position(self):
        point = self.wintypes.POINT()
        if not self.u.GetCursorPos(ctypes.byref(point)):
            raise RuntimeError('Windows에서 마우스 위치를 읽지 못했습니다.')
        return point.x, point.y

    def grid_bounds(self):
        r = self.api.rect(self.grid)
        return r.left, r.top, r.right, r.bottom

    def window_at(self, point):
        return int(self.u.WindowFromPoint(self.wintypes.POINT(int(point[0]), int(point[1]))) or 0)

    def check(self):
        """누르기 전 확인: 중지 요청, MES가 맨 앞인지, 사용자가 누르고 있는 키·버튼."""
        u = self.u
        if self.stop.is_set() or u.GetAsyncKeyState(0x78) & 0x8000:
            raise Stopped('F9 중지')
        if u.GetForegroundWindow() != self.root:
            raise FocusLost()
        if any(u.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 16, 17, 18, 91, 92)):
            raise RuntimeError('마우스 버튼 또는 보조 키가 눌려 있어 중단했습니다.')

    def _send(self, flags, x=0, y=0, data=0):
        item = self.api.Input()
        item.type = 0
        item.payload.mi.dx = x
        item.payload.mi.dy = y
        item.payload.mi.data = data & 0xffffffff
        item.payload.mi.flags = flags
        if self.u.SendInput(1, ctypes.byref(item), ctypes.sizeof(self.api.Input)) != 1:
            raise RuntimeError('Windows가 마우스 입력을 받지 않았습니다.')

    def move(self, point):
        u = self.u
        left, top = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        width, height = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        x, y = int(point[0]), int(point[1])
        if width <= 1 or height <= 1 or not (left <= x < left + width and top <= y < top + height):
            raise RuntimeError('MES 화면이 모니터 표시 범위 밖에 있습니다.')
        # 가상 화면의 픽셀 한가운데로 보낸다.
        unit_x, unit_y = 65536.0 / width, 65536.0 / height
        aim_x, aim_y = (x - left + 0.5) * unit_x, (y - top + 0.5) * unit_y
        if self.holding:
            # 드래그 도중에는 예전 좌표가 보고되어도 다른 행으로 과보정하지 않는다.
            for _ in range(2):
                if u.GetForegroundWindow()!=self.root:raise DropInterrupted()
                if self.stop.is_set() or u.GetAsyncKeyState(0x78)&0x8000:raise Stopped('F9 중지')
                self._send(0x8000|0x4000|0x0001,int(aim_x),int(aim_y))
                for _ in range(6):
                    now=self.position()
                    if abs(now[0]-x)<=1 and abs(now[1]-y)<=1:return now
                    self.sleep(.004)
            return self.position()
        # 직전 위치를 돌려주는 PC에서 오차를 누적해 다음 행까지 넘어가지 않도록
        # 같은 목표를 유지한다. 버튼을 누르기 전만 화면 좌표로 한 번 더 맞춘다.
        self.check()
        self._send(0x8000 | 0x4000 | 0x0001, int(aim_x), int(aim_y))
        for attempt in range(10):
            now = self.position()
            if now == (x,y) or (attempt and in_start_cell(now, (x,y), self.press_cell)):
                return now
            if attempt == 5:
                self.check()
                if not u.SetCursorPos(x, y):
                    raise RuntimeError('Windows에서 마우스를 업체 칸으로 옮기지 못했습니다.')
            self.sleep(.004)
        return self.position()

    def hold(self, start):
        """start를 누른 채로 둡니다. 반드시 drop()으로 놓습니다."""
        self.check()
        if self.last_press is not None:
            (px, py), at = self.last_press
            if abs(px - start[0]) <= 16 and abs(py - start[1]) <= 16:
                wait = self.double_click - (self.clock() - at)
                if wait > 0:   # 같은 자리를 연달아 누르면 더블클릭(자동 맞춤)이 되므로 간격을 둡니다.
                    self.sleep(wait)
        self.check()
        if not in_start_cell(self.position(), start, self.press_cell):
            self.move(start)
        self.check()
        if self.press_bounds is not None:
            self.api.verify(self.grid)
            if self.grid_bounds() != self.press_bounds:
                raise RuntimeError('누르기 직전에 MES 업체 표가 움직였습니다.')
        actual = self.position()
        if not in_start_cell(actual, start, self.press_cell):
            raise RuntimeError('누르기 직전 업체 칸 위치가 다릅니다. 목표 {} · 실제 {}'.format(start,actual))
        if self.window_at(start)!=self.grid or self.window_at(actual)!=self.grid:
            raise RuntimeError('누르기 직전에 다른 창이 업체 칸을 가렸습니다.')
        self.last_press = (actual, self.clock())
        self.presses += 1
        self.holding = True
        self._send(self.press_flag)

    def drop(self):
        """누르고 있던 버튼을 놓습니다(누르고 있지 않아도 놓기 입력을 보내 안전하게 둡니다)."""
        self._send(self.release_flag)
        self.holding = False

    def drag(self, start, end):
        """출발 행 안에서 드래그를 시작해 목표 행으로 바로 간다. 중간 행을 경유하지 않는다."""
        u=self.u
        self.trace=''
        def check_live():
            if u.GetForegroundWindow()!=self.root:raise DropInterrupted()
            if self.stop.is_set() or u.GetAsyncKeyState(0x78)&0x8000:raise Stopped('F9 중지')
        def geometry():
            if not hasattr(self.api,'rect'):return None
            self.api.verify(self.grid)
            r=self.api.rect(self.grid)
            return r.left,r.top,r.right,r.bottom
        def valid(position,rect):
            x,y=position
            if not rect:return abs(x-end[0])<=2 and abs(y-end[1])<=1
            a,b,w,h=rect
            half=(y-b)*2
            intended=half<h if end[1]<start[1] else half>=h
            return (intended and a+2<=x<a+w-2 and b+2<=y<b+h-2 and
                    abs(x-end[0])<=3 and abs(y-end[1])<=max(1,min(3,h//8)))
        def hit_at(point):
            hit=self.window_at(point)
            if hit==self.grid:return '표'
            return self.api.drop_kind(self.grid,point,hit) if hasattr(self.api,'drop_kind') else None
        src,dst=getattr(self,'drag_cells',(None,None))
        bounds=geometry()
        if self.window_at(end)!=self.grid:
            raise RuntimeError('목표 업체 칸이 다른 창에 가려졌습니다. 이동을 시작하지 않았습니다.')
        self.hold(start)
        try:
            check_live()
            offset=min(12,max(0,src[2]//3)) if src else 10
            lead=(start[0]+offset,start[1])
            if offset>=5 and self.window_at(lead)==self.grid:
                self.move(lead)
                self.sleep(.026)
            check_live()
            if geometry()!=bounds:
                raise RuntimeError('드래그 중 MES 표 위치가 바뀌었습니다.')
            kind=hit_at(end)
            if not kind:
                self.trace='목표 칸 가림 · 출발 행에서 중지'
                raise RuntimeError('다른 창이 목표 업체 칸을 가렸습니다.')
            # 첫 이동으로 드래그를 여는 표도 있다. 목표 행 안에서 한 번 더 움직여 놓을 지점을 확정한다.
            if dst and dst[2]>=32:
                self.move((end[0]+5,end[1]))
                self.sleep(.017)
                check_live()
            self.move(end)
            self.sleep(.033)
            check_live()
            actual=self.position()
            self.trace='놓기 {} · 좌표 차이 ({}, {})'.format(kind,actual[0]-end[0],actual[1]-end[1])
            if geometry()!=bounds or not valid(actual,dst) or not hit_at(actual):
                raise RuntimeError('목표 업체 칸 도달 여부를 확인하지 못했습니다.')
            check_live()
        except (RuntimeError,OSError):
            # 검증에 실패하면 동일한 표 안일 때만 원래 칸으로 돌아가 버튼을 놓는다.
            try:
                if (u.GetForegroundWindow()==self.root and geometry()==bounds and
                        hit_at(start) and not self.stop.is_set()):
                    self.move(start)
                    self.sleep(.022)
            except Exception:pass
            raise
        finally:
            self.drop()


    def click(self, point):
        """point를 한 번 누릅니다(움직이지 않고 눌렀다 놓음)."""
        self.hold(point)
        try:
            self.sleep(0.012)
        finally:
            self.drop()

    def restore(self):
        try:
            self.move(self.home)
        except Exception:
            pass


DAY_VALUE = re.compile(
    r'^(?:생산일(?:자)?\s*[:：]?\s*)?([0-9]{4})\s*[-./년]\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})'
    r'(?:\s*[일.])?(?:\s*[(]?[월화수목금토일](?:요일)?[)]?)?'
    r'(?:[ T]+(?:오전\s*|오후\s*)?[0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.\d+)?)?(?:\s*[AP]M)?)?$',
    re.IGNORECASE)


def extract_day(value):
    text = unicodedata.normalize('NFKC', str(value or '')).strip()
    # 일부 컨트롤은 숫자와 구분 기호 사이에 눈에 보이지 않는 방향 제어 문자를 넣는다.
    if not text.isascii():
        text = ''.join(c for c in text if unicodedata.category(c) != 'Cf').strip()
        text = re.sub('[‐‑‒–−]', '-', text)
    match = DAY_VALUE.fullmatch(text) or re.fullmatch(r'([0-9]{4})([0-9]{2})([0-9]{2})', text)
    if not match:
        return None
    try:
        return date(*map(int, match.groups())).isoformat()
    except ValueError:
        return None


def in_date_band(bounds, table, tab):
    # 세척일보의 탭 줄과 왼쪽 세척 표 사이. 뒷문서, 아래쪽 지시일, 다른 표의 셀은 배제한다.
    left, top, width, _ = box(table)
    x, y, w, h = bounds
    bottom = box(tab)[1]+box(tab)[3]
    return (0 < w <= width+4 and 0 < h <= top-bottom+4 and left-2 <= x and x+w <= left+width+3
            and bottom-2 <= y and y+h <= top+2)


def date_fields(elements, table, tab):
    for item in elements:
        if (item.get('kind') != 'element' or item.get('role') in (24, 25, 26, 27, 28, 29) or not item.get('state_known')
                or item.get('offscreen') or item.get('password') or not in_date_band(box(item), table, tab)):
            continue
        yield item


def _native_day_fields(report, table, tab, allow_uia):
    """같은 화면 판독에서만 날짜와 편집기 핸들을 함께 재사용한다."""
    target = report.get('target') or {}
    root = target.get('handle')
    if os.name != 'nt' or not root or not target.get('pid') or target.get('title') != 'ROOT MES':
        return []
    key = (root, target['pid'], box(table), box(tab), allow_uia)
    cached = report.get('_native_day')
    if cached and cached[0] == key:
        return cached[1]
    from ctypes import wintypes as wt
    import ctypes as ct
    u = ct.WinDLL('user32', use_last_error=True)
    signatures = {
        'GetForegroundWindow': ([], wt.HWND),
        'GetClassNameW': ([wt.HWND, wt.LPWSTR, ct.c_int], ct.c_int),
        'GetAncestor': ([wt.HWND, wt.UINT], wt.HWND),
        'WindowFromPoint': ([wt.POINT], wt.HWND),
        'IsWindowEnabled': ([wt.HWND], wt.BOOL),
        'GetWindowRect': ([wt.HWND, ct.POINTER(wt.RECT)], wt.BOOL),
        'IsChild': ([wt.HWND, wt.HWND], wt.BOOL),
        'IsWindowVisible': ([wt.HWND], wt.BOOL),
        'GetWindowThreadProcessId': ([wt.HWND, ct.POINTER(wt.DWORD)], wt.DWORD),
        'GetWindowLongW': ([wt.HWND, ct.c_int], wt.LONG),
        'SendMessageTimeoutW': ([wt.HWND, wt.UINT, wt.WPARAM, ct.c_void_p, wt.UINT, wt.UINT,
                                 ct.POINTER(ct.c_size_t)], ct.c_ssize_t),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(u, name)
        fn.argtypes, fn.restype = args, result
    if u.GetForegroundWindow() != root:
        return []
    protected = {n.get('handle') for n in report['records'] if n.get('kind') == 'element'
                 and n.get('password') and n.get('role') in (42, 46, 47)}
    controls = {}
    def identify(hwnd):
        if not hwnd or hwnd == root or hwnd in protected:
            return
        pid, rect = wt.DWORD(), wt.RECT()
        u.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if (pid.value != target['pid'] or u.GetAncestor(hwnd, 2) != root or not u.IsChild(root, hwnd)
                or not u.IsWindowVisible(hwnd) or not u.GetWindowRect(hwnd, ct.byref(rect))):
            return
        bounds = (rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top)
        if not in_date_band(bounds, table, tab):
            return
        klass = ct.create_unicode_buffer(256)
        if not u.GetClassNameW(hwnd, klass, len(klass)):
            return
        name = klass.value.upper()
        edit = name == 'EDIT' or name.startswith('WINDOWSFORMS10.EDIT.')
        if not edit and not name.startswith(('WINDOWSFORMS10.WINDOW.', 'DEVEXPRESS.')):
            return
        style = u.GetWindowLongW(hwnd, -16) if edit else 0
        if style & 0x20:  # ES_PASSWORD
            protected.add(hwnd)
            return
        return dict(kind='element', role=47, parent=-1, handle=hwnd, bounds=bounds,
                    state_known=True, enabled=bool(u.IsWindowEnabled(hwnd) and not style & 0x800),
                    offscreen=False, password=False, name='', value='', source='EDIT' if edit else '창')

    for rec in report['records']:
        if rec.get('kind') != 'native_window':
            continue
        field = identify(rec['handle'])
        if not field:
            continue
        hwnd = field['handle']
        x, y, w, h = field['bounds']
        hit = u.WindowFromPoint(wt.POINT(x+w//3, y+h//2))
        if hit != hwnd:
            # 입력 초점에 따라 WinForms가 내부 EDIT를 새로 만들기도 한다.
            if not hit or not u.IsChild(hwnd, hit):
                continue
            child = identify(hit)
            if not child:
                continue
            controls[hit] = child
        controls[hwnd] = field
    if len(controls) > 16:
        return []
    controls = {hwnd:f for hwnd,f in controls.items() if not any(
        h and (hwnd == h or u.IsChild(hwnd, h) or u.IsChild(h, hwnd)) for h in protected)}
    for hwnd, field in controls.items():
        if u.GetForegroundWindow() != root:
            return []
        buf, result = ct.create_unicode_buffer(128), ct.c_size_t()
        # DevExpress는 EDIT 대신 바깥쪽 WinForms 창에서만 WM_GETTEXT에 응답하기도 한다.
        if u.SendMessageTimeoutW(hwnd, 0x000D, len(buf), ct.byref(buf), 2, 120, ct.byref(result)):
            field['value'] = extract_day(buf.value)
    if allow_uia and controls and not any(f['value'] for f in controls.values()):
        for hwnd, value in uia_dates(controls, target['pid']):
            day = extract_day(value)
            if hwnd in controls and day:
                controls[hwnd].update(source='UIA', value=day)
    if u.GetForegroundWindow() != root:
        return []
    fields = [f for f in controls.values() if f['value']]
    # 같은 날짜를 내놓는 부모와 자식은 편집 칸 하나다.
    fields = [f for f in fields if not any(other['value'] == f['value'] and
              u.IsChild(other['handle'], f['handle']) for other in fields if other is not f)]
    report['_native_day'] = (key, fields)
    return fields


def native_day_nodes(report, table, tab):
    return _native_day_fields(report, table, tab, True)


def read_native_dates(report, table, tab, allow_uia=True):
    for field in _native_day_fields(report, table, tab, allow_uia):
        yield field['source'], field['bounds'], field['value']


def uia_dates(handles, pid):
    """MSAA에 날짜가 안 보이는 사용자 지정 편집기는 Windows UI Automation으로 한 번 더 확인한다."""
    import base64
    import os
    from pathlib import Path
    import subprocess
    ps = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
foreach ($h in $env:ORDER_DATE_HANDLES.Split(',')) {
 try {
  $e=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]([long]$h))
  if (!$e -or $e.Current.ProcessId -ne [int]$env:ORDER_DATE_PID -or $e.Current.IsOffscreen -or $e.Current.IsPassword) {continue}
  $values=@()
  $p=$null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$p)) {$values+=$p.Current.Value}
  if (!$values.Count -or !$values[0]) {$values=@($e.Current.Name)}
  foreach ($v in $values) {
   if ($v -and $v.Length -lt 90 -and $v -match '\d{4}') {
    [Console]::WriteLine($h+' '+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($v)))
   }
  }
 } catch {}
}
"""
    env = dict(os.environ, ORDER_DATE_HANDLES=','.join(map(str, handles)), ORDER_DATE_PID=str(pid))
    powershell = Path(env.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        run = subprocess.run([str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-STA',
                              '-EncodedCommand', base64.b64encode(ps.encode('utf-16le')).decode('ascii')],
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW, timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        return
    for line in run.stdout.splitlines():
        try:
            hwnd, value = line.split(b' ', 1)
            yield int(hwnd), base64.b64decode(value, validate=True).decode('utf-8')
        except (UnicodeError, ValueError):
            continue



def is_production_label(n):
    return (n.get('role') not in (24,25,26,27,28,29) and not n.get('offscreen')
            and not n.get('password') and min(box(n)[2:])>0
            and re.sub(r'[\s:：]','',str(n.get('name') or '')) in ('생산일','생산일자'))


def node_day(n):
    return (extract_day(n.get('value')) or extract_day(n.get('name')) or
            (extract_day(n.get('description')) if n.get('role') in (47,42) else None))


class ProductionDateError(RuntimeError):
    def __init__(self,reason,table,tab,fields,report):
        super().__init__(reason)
        visible=[(n.get('role'),box(n),bool(node_day(n))) for n in fields if n.get('role') in (42,47)]
        self.context='생산일 위치 · 탭 {} · 기준 표 {} · 날짜 칸 {} · 기본 창 {}개'.format(
            box(tab),box(table),visible[:4],sum(n.get('kind')=='native_window' for n in report['records']))


def production_field(report,table,tab):
    """세척일보의 생산일 입력칸만 사용한다. 저장 파일 날짜는 MES 판독에 쓰지 않는다."""
    fields=list(date_fields(report['records'],table,tab))
    labels=[]
    for n in fields:
        if is_production_label(n):
            labels.append(box(n))
    left=box(table)[0]

    def location(b):
        x,y,w,h=b
        # 생산일 라벨이 있으면 바로 오른쪽, 없으면 왼쪽 표 위의 첫 날짜 칸.
        near=any(-4<=x-lx-lw<=max(14,h) and abs(2*y+h-2*ly-lh)<=max(h,lh)
                 for lx,ly,lw,lh in labels)
        # 왼쪽 표 가장자리부터 두 글자 높이 안팎에 있는 날짜 편집기.
        first=-2<=x-left<=max(52,4*h)
        return 0 if near else 1 if first else 2

    choices=[]
    for n in fields:
        role=n.get('role')
        b=box(n)
        value=extract_day(n.get('value'))
        # DevExpress의 accName/description은 조회 전 문구를 보관할 수 있다.
        current=node_day(n)
        if not current:continue
        editor=role in (47,42)
        source=0 if value else 1 if extract_day(n.get('name')) else 2
        rank=(location(b),0 if editor else 1,source,0 if role==47 else 1)
        choices.append((rank,current,b,n.get('handle') or 0))
    if choices:
        best=min(c[0] for c in choices)
        choices=[c for c in choices if c[0]==best]
        if len({c[1] for c in choices})>1 and os.name=='nt':
            # 겹친 탭에 날짜 컨트롤이 둘 보이면 실제 맨 앞에 있는 창을 확인한다.
            user=ctypes.WinDLL('user32',use_last_error=True)
            user.WindowFromPoint.argtypes=[wintypes.POINT]
            user.WindowFromPoint.restype=wintypes.HWND
            visible=[]
            for c in choices:
                x,y,w,h=c[2]
                if user.WindowFromPoint(wintypes.POINT(x+w//2,y+h//2))==c[3]:
                    visible.append(c)
            if visible:choices=visible
    days={c[1] for c in choices}
    if len(days)!=1:
        # 날짜 칸의 Windows 편집값으로 한 번 더 대조. 다른 위치의 날짜는 섞지 않는다.
        native=[]
        for kind,b,day in read_native_dates(report,table,tab):
            if not day:continue
            if choices:
                x,y,w,h=b
                if not any(tx-2<=x+w//2<=tx+tw+2 and ty-2<=y+h//2<=ty+th+2
                           for _,_,(tx,ty,tw,th),_ in choices):
                    continue
            native.append(((location(b),kind!='EDIT'),day))
        if native:
            best=min(rank for rank,_ in native)
            corroborated={d for rank,d in native if rank==best}
            if not days or (len(corroborated)==1 and corroborated<=days):
                days=corroborated
    if len(days)==1:
        day=next(iter(days))
        return day,('day',day)
    if days:
        raise ProductionDateError('세척일보 생산일이 여러 개로 읽힙니다. 감지한 날짜 · '+', '.join(sorted(days)),
                                  table,tab,fields,report)
    raise ProductionDateError('MES 세척일보의 생산일 값을 확인하지 못했습니다. 점검 결과에 판독 위치를 기록했습니다.',
                              table,tab,fields,report)
