"""Standalone snapshot-based MTF/SFR test window."""
from datetime import datetime
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import cv2
from PIL import Image,ImageTk
from metrics import read_image
from sfr_engine import default_executable,run_measurement,export_measurement
from siemens_engine import analyze_siemens_frame,export_siemens_measurement
from display_dpi import ui_pixels


class SfrPanel:
    def __init__(self,app,parent=None):
        self.app=app
        self.parent=parent if parent is not None else app.root
        self.top=None
        self.window=None
        self.frame=None
        self.frame_is_live=False
        self.roi=None
        self.result=None
        self.raw=None
        self.measurement_mode='sfr'
        self.cancel_supported=False
        self.busy=False
        self.cancel=threading.Event()
        self.events=queue.Queue()
        self.timer=None

    def show(self):
        if self.window is not None:
            self.top.deiconify()
            self.top.lift()
            return
        self.top=tk.Toplevel(self.app.root)
        self.top.title('MTF / SFR 测试')
        self.top.geometry('1200x820')
        self.top.minsize(900,650)
        self.top.protocol('WM_DELETE_WINDOW',self.hide)
        self.window=ttk.Frame(self.top)
        self.window.pack(fill='both',expand=True)
        px = lambda value: ui_pixels(self.app.root, value)
        self.window.columnconfigure(0,weight=1)
        self.window.rowconfigure(2,weight=3)
        self.window.rowconfigure(3,weight=2)
        self.path=tk.StringVar(value=str(default_executable()))
        toolbar=ttk.Frame(self.window,padding=(6,5))
        toolbar.grid(row=0,column=0,sticky='ew')
        toolbar.columnconfigure((0,1,2),weight=1,uniform='actions')
        self.controls=[]
        for index,(text,fn) in enumerate([('获取当前原始帧',self.snapshot),('打开照片',self.open_image),
                        ('分析斜边选区',self.measure),('一键西门子星',self.measure_siemens),
                        ('导出结果包',self.export)]):
            b=ttk.Button(toolbar,text=text,command=fn)
            b.grid(row=index//3,column=index%3,sticky='ew',padx=2,pady=2)
            self.controls.append(b)
        self.cancel_button=ttk.Button(toolbar,text='取消分析',command=lambda:self.cancel.set())
        self.cancel_button.grid(row=1,column=2,sticky='ew',padx=2,pady=2)
        options=ttk.Frame(self.window,padding=(8,0,8,4))
        options.grid(row=1,column=0,sticky='ew')
        options.columnconfigure(3,weight=1)
        self.encoding=tk.StringVar(value='sRGB')
        ttk.Label(options,text='亮度编码').grid(row=0,column=0,sticky='w')
        self.encoding_box=ttk.Combobox(options,textvariable=self.encoding,values=('sRGB','linear'),width=7,state='readonly')
        self.encoding_box.grid(row=0,column=1,padx=5)
        self.encoding.trace_add('write',lambda *_:self.invalidate())
        ttk.Button(options,text='斜边引擎设置',command=self.toggle_engine).grid(row=0,column=2,padx=5)
        self.engine_settings=ttk.Frame(options)
        self.engine_settings.columnconfigure(0,weight=1)
        ttk.Entry(self.engine_settings,textvariable=self.path).grid(row=0,column=0,sticky='ew')
        ttk.Button(self.engine_settings,text='选择 EXE',command=self.browse).grid(row=0,column=1,padx=4)
        ttk.Button(self.engine_settings,text='打开 MTF Mapper',command=self.open_gui).grid(row=0,column=2)
        self.canvas=tk.Canvas(self.window,bg='#15222d',width=1,height=px(280),highlightthickness=0)
        self.canvas.grid(row=2,column=0,sticky='nsew',padx=8,pady=(0,5))
        self.canvas.bind('<Configure>',lambda e:self.draw_image())
        self.canvas.bind('<ButtonPress-1>',self.begin_roi)
        self.canvas.bind('<B1-Motion>',self.drag_roi)
        self.canvas.bind('<ButtonRelease-1>',self.end_roi)
        lower=ttk.Frame(self.window)
        lower.grid(row=3,column=0,sticky='nsew',padx=8,pady=(0,5))
        lower.columnconfigure(0,weight=2,uniform='result')
        lower.columnconfigure(1,weight=3,uniform='result')
        lower.rowconfigure(0,weight=1)
        results=ttk.LabelFrame(lower,text='单次测量结果',padding=6)
        results.grid(row=0,column=0,sticky='nsew',padx=(0,6))
        self.value=tk.StringVar(value='MTF50：未测；结果对应固定快照，不是持续实时测量。')
        self.result_text=tk.Text(results,width=1,height=4,wrap='word',relief='flat',bg='#f8fafc',fg='#172b45',font=('Microsoft YaHei',12))
        scroll=ttk.Scrollbar(results,command=self.result_text.yview)
        self.result_text.configure(yscrollcommand=scroll.set,state='disabled')
        scroll.pack(side='right',fill='y')
        self.result_text.pack(fill='both',expand=True)
        self.value.trace_add('write',self.update_result_text)
        self.update_result_text()
        self.plot=tk.Canvas(lower,bg='white',width=1,height=px(170),highlightthickness=0)
        self.plot.grid(row=0,column=1,sticky='nsew')
        self.plot.bind('<Configure>',lambda e:self.draw_plot())
        self.status=tk.StringVar(value='西门子星：一键自动定位；斜边：框选后分析。使用原始快照。')
        status_box=ttk.Frame(self.window,height=px(46))
        status_box.grid(row=4,column=0,sticky='ew',padx=8)
        status_box.pack_propagate(False)
        label=ttk.Label(status_box,textvariable=self.status,anchor='nw')
        label.pack(fill='both',expand=True)
        status_box.bind('<Configure>',lambda e:label.configure(wraplength=max(100,e.width)))
        self.frame=None
        self.frame_is_live=False
        self.display_frame=None
        self.roi=None
        self.result=None
        self.cancel=threading.Event()
        self.timer=self.window.after(80,self.poll)
        if getattr(self.app,'raw_frame',None) is not None:
            self.snapshot()

    def toggle_engine(self):
        if self.engine_settings.winfo_manager():
            self.engine_settings.grid_remove()
        else:
            self.engine_settings.grid(row=1,column=0,columnspan=4,sticky='ew',pady=(5,0))

    def update_result_text(self,*_):
        self.result_text.configure(state='normal')
        self.result_text.delete('1.0','end')
        self.result_text.insert('1.0',self.value.get())
        self.result_text.configure(state='disabled')

    def invalidate(self):
        self.result=None
        self.raw=None
        self.display_frame=None
        if self.window is not None:
            self.value.set('MTF50：未测；输入或选区已更改，请重新分析。')
            self.draw_plot()
            if self.frame is not None:
                self.draw_image()

    def browse(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.window,title='选择 mtf_mapper.exe（命令行程序）',filetypes=[('EXE','*.exe')])
        if path:self.path.set(path)

    def open_gui(self):
        path=Path(self.path.get()).parent/'mtf_mapper_gui.exe'
        if not path.exists():
            messagebox.showerror('未找到程序','请选择 MTF Mapper bin 目录中的 mtf_mapper.exe',parent=self.window)
            return
        # Explicit user click opens the standalone interactive software.
        try:subprocess.Popen([str(path)],cwd=path.parent)
        except OSError as exc:messagebox.showerror('启动失败',str(exc),parent=self.window)

    def set_frame(self,frame,source,is_live=False):
        self.frame=frame.copy()
        self.frame_is_live=bool(is_live)
        self.display_frame=None
        self.source=source
        self.captured_at=datetime.now().astimezone().isoformat(timespec='milliseconds')
        self.roi=None
        self.invalidate()
        self.status.set(f'快照：{source} · {frame.shape[1]}×{frame.shape[0]} · 可框选斜边或直接测量西门子星')
        self.draw_image()

    def snapshot(self):
        if self.busy:return
        if self.app.raw_frame is None or self.app.live_unavailable():
            self.status.set('没有有效输入，请先连接采集卡或打开照片。')
            return
        source=str(self.app.session.source) if self.app.session else '当前画面'
        self.set_frame(self.app.raw_frame,source,is_live=True)

    def open_image(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.window,filetypes=[('图像','*.png *.jpg *.jpeg *.bmp *.tif *.tiff')])
        if path:
            try:self.set_frame(read_image(path),path)
            except Exception as exc:self.status.set(str(exc))

    def draw_image(self):
        if self.window is None:return
        self.canvas.delete('all')
        if self.frame is None:return
        shown=self.display_frame if self.display_frame is not None else self.frame
        h,w=shown.shape[:2]
        cw,ch=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        s=min(1.,cw/w,ch/h)
        iw,ih=max(1,round(w*s)),max(1,round(h*s))
        self.display=(cw-iw)/2,(ch-ih)/2,iw,ih
        pic=Image.fromarray(cv2.cvtColor(shown,cv2.COLOR_BGR2RGB)).resize((iw,ih),Image.Resampling.LANCZOS)
        self.photo=ImageTk.PhotoImage(pic,master=self.window)
        self.canvas.create_image(self.display[0],self.display[1],image=self.photo,anchor='nw')
        self.draw_rect()

    def point(self,e):
        ox,oy,iw,ih=self.display
        h,w=self.frame.shape[:2]
        return round(max(0,min(w,(e.x-ox)*w/iw))),round(max(0,min(h,(e.y-oy)*h/ih)))

    def begin_roi(self,e):
        if self.busy or self.frame is None:return
        self.anchor=self.point(e)
        self.roi=(*self.anchor,*self.anchor)
        self.invalidate()

    def drag_roi(self,e):
        if self.busy or self.frame is None or not hasattr(self,'anchor'):return
        x,y=self.point(e);a,b=self.anchor
        self.roi=(min(a,x),min(b,y),max(a,x),max(b,y))
        self.draw_rect()

    def end_roi(self,e):
        self.drag_roi(e)
        if hasattr(self,'anchor'):del self.anchor
        if self.roi:self.status.set(f'原图选区：{self.roi}；点击“分析选区”。')

    def draw_rect(self):
        self.canvas.delete('roi')
        if self.roi is None:return
        ox,oy,iw,ih=self.display;h,w=self.frame.shape[:2]
        x0,y0,x1,y1=self.roi
        self.canvas.create_rectangle(ox+x0*iw/w,oy+y0*ih/h,ox+x1*iw/w,oy+y1*ih/h,outline='#ffcf40',width=2,tags='roi')

    def measure(self):
        if self.busy:return
        if self.frame is None or self.roi is None:
            self.status.set('请先获取图像并框选单条斜边。');return
        frame=self.frame.copy();roi=self.roi;encoding=self.encoding.get();exe=self.path.get()
        self.measurement_mode='sfr'
        self.cancel_supported=True
        self.invalidate();self.busy=True;self.cancel.clear()
        for b in self.controls:b.configure(state='disabled')
        self.encoding_box.configure(state='disabled')
        self.status.set('MTF Mapper 正在后台分析；主界面采集和评分继续运行。')
        def work():
            try:self.events.put(('ok',run_measurement(exe,frame,roi,encoding,self.cancel)))
            except Exception as exc:self.events.put(('error',str(exc)))
        self.worker=threading.Thread(target=work,daemon=True)
        self.worker.start()

    def measure_siemens(self):
        """Automatically detect and measure stars in one frozen frame."""
        if self.busy:return
        if self.frame_is_live:
            if self.app.raw_frame is None or self.app.live_unavailable():
                self.status.set('当前采集帧已失效，请重新连接采集卡后再测量。')
                return
            self.snapshot()
        if self.frame is None:
            self.snapshot()
        if self.frame is None:
            self.status.set('请先连接采集卡、打开照片，或获取当前原始帧。')
            return
        frame=self.frame.copy()
        self.roi=None
        self.measurement_mode='siemens'
        self.cancel_supported=False
        self.invalidate();self.busy=True;self.cancel.clear()
        for b in self.controls:b.configure(state='disabled')
        self.encoding_box.configure(state='disabled')
        self.cancel_button.configure(state='disabled')
        self.status.set('正在自动搜索西门子星的位置和范围；使用当前固定快照。')
        encoding=self.encoding.get()
        def work():
            try:self.events.put(('siemens_ok',analyze_siemens_frame(frame,encoding=encoding)))
            except Exception as exc:self.events.put(('error',str(exc)))
        self.worker=threading.Thread(target=work,daemon=True)
        self.worker.start()

    def poll(self):
        try:
            kind,data=self.events.get_nowait()
            self.busy=False
            for b in self.controls:b.configure(state='normal')
            self.encoding_box.configure(state='readonly')
            self.cancel_button.configure(state='normal')
            if kind=='error':self.status.set('测量未完成：'+data)
            else:
                if kind=='siemens_ok':
                    self.result=data
                    self.raw=None
                    self.mode='siemens'
                else:
                    self.result,self.raw=data
                    self.mode='sfr'
                self.result.update(source=self.source,snapshot_at=self.captured_at)
                if self.mode=='siemens':
                    lines=[]
                    star_warnings=[]
                    for star in self.result['stars']:
                        metrics=[]
                        for key in ('mtf50_cpp','mtf20_cpp','mtf10_cpp'):
                            value=star.get(key)
                            metrics.append('N/A' if value is None else f'{value:.4f}')
                        lines.append(f"{star['label']} · MTF50/20/10 { ' / '.join(metrics)} c/p · {star.get('cycles','?')} 周期")
                        star_warnings.extend(f"{star['label']}：{warning}" for warning in star.get('warnings',[]))
                    self.value.set(f"西门子星 · 自动检测到 {len(self.result['stars'])} 个\n"+ '\n'.join(lines)+
                                   f"\n方波基波归一化 · {self.result['encoding']} · 单次快照 · 耗时 {self.result['analysis_ms']:.0f} ms"+
                                   (('\n提示：'+'；'.join(star_warnings)) if star_warnings else ''))
                    self.status.set(('已检测并透视校正图卡' if self.result['card_rectified'] else '未检测到完整卡片边框，直接检测画面内星标')+
                                    f"；自动定位 {len(self.result['stars'])} 个星标；快照 {self.captured_at}。轮廓：绿色为有效测量，橙色为参数不可用。")
                else:
                    value=self.result['mtf50_cpp']
                    score='N/A' if value is None else f'{value:.4f} cycles/pixel'
                    self.value.set(f"MTF50：{score} · 斜边 {self.result['edge_angle_deg']:.2f}° · 耗时 {self.result['analysis_ms']:.0f} ms\n"+'；'.join(self.result['warnings']))
                    self.status.set(f'测量完成，结果对应快照 {self.captured_at}；亮度编码：{self.result["encoding"]}')
                if self.mode=='siemens':
                    self.display_frame=self.result['overlay']
                    self.draw_image()
                else:
                    self.draw_image()
                self.draw_plot()
        except queue.Empty:pass
        self.timer=self.window.after(80,self.poll)

    def draw_plot(self):
        if self.window is None:return
        c=self.plot;c.delete('all')
        w,h=max(c.winfo_width(),250),max(c.winfo_height(),130)
        left,top,right,bottom=55,18,w-20,h-35
        if self.result and getattr(self,'mode',None)=='siemens':
            ymax=max(1.2,max((max(s['mtf']) for s in self.result['stars'] if s.get('mtf')),default=1.)*1.1)
        else:
            ymax=max(1.2,max(self.result['sfr'][:33])*1.1) if self.result else 1.2
        for y in (0,.5,1.):
            yy=bottom-y/ymax*(bottom-top)
            c.create_line(left,yy,right,yy,fill='#dddddd')
            c.create_text(left-7,yy,text=f'{y:g}',anchor='e')
        for x in (0,.1,.2,.3,.4,.5):
            xx=left+x/.5*(right-left)
            c.create_text(xx,bottom+10,text=f'{x:g}')
        c.create_text((left+right)/2,h-7,text='Spatial frequency (cycles/pixel) — Nyquist 0.5')
        c.create_text(4,7,text='MTF' if self.result and getattr(self,'mode',None)=='siemens' else 'SFR',anchor='nw')
        if self.result and getattr(self,'mode',None)=='siemens':
            colors=('#1677bd','#d36b00','#238a50')
            legend_x=left
            for index,star in enumerate(self.result['stars']):
                if not star.get('mtf'):
                    continue
                points=[]
                for f,v in zip(star['frequencies_cpp'],star['mtf']):
                    if f > .5:
                        continue
                    points.extend((left+f/.5*(right-left),bottom-v/ymax*(bottom-top)))
                if len(points)>=4:
                    c.create_line(*points,fill=colors[index%len(colors)],width=2)
                    c.create_text(legend_x,top+7,text=star['label'],anchor='nw',fill=colors[index%len(colors)])
                    legend_x+=82
        elif self.result:
            points=[]
            for f,v in zip(self.result['frequencies_cpp'][:33],self.result['sfr'][:33]):
                points.extend((left+f/.5*(right-left),bottom-v/ymax*(bottom-top)))
            c.create_line(*points,fill='#1677bd',width=2)
            v=self.result['mtf50_cpp']
            if v is not None:
                x=left+v/.5*(right-left)
                c.create_line(x,top,x,bottom,fill='#ca6500',dash=(4,3))

    def export(self):
        if self.result is None:
            self.status.set('请先完成一次有效测量');return
        path=filedialog.asksaveasfilename(parent=self.window,defaultextension='.zip',filetypes=[('SFR 结果包','*.zip')])
        if path:
            try:
                if getattr(self,'mode',None)=='siemens':
                    export_siemens_measurement(path,self.result,self.frame)
                    self.status.set('已导出原图、三处测量结果、测量汇总及曲线 CSV、标注图和校正图：'+path)
                else:
                    export_measurement(path,self.result,self.raw,self.frame)
                    self.status.set('已导出原始帧、选区、SFR CSV、参数 JSON 和引擎原始输出：'+path)
            except Exception as exc:self.status.set('导出失败：'+str(exc))

    def hide(self):
        if self.top is not None:
            self.top.withdraw()

    def close(self):
        self.cancel.set()
        if hasattr(self,'worker') and self.worker.is_alive():self.worker.join(1)
        if self.window is not None:
            if self.timer is not None:self.window.after_cancel(self.timer)
            self.top.destroy();self.top=None;self.window=None
