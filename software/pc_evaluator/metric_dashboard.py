"""Prominent vertical metrics with supporting measurement details."""
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

BG = '#edf2f7'
INK = '#172b45'
MUTED = '#52677f'


def apply_theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont'):
        tkfont.nametofont(name, root=root).configure(family='Microsoft YaHei', size=12)
    root.configure(bg=BG)
    style.configure('.',font=('Microsoft YaHei',12),background=BG,foreground=INK)
    for field in ('TEntry', 'TCombobox', 'TSpinbox'):
        style.configure(field,font=('Microsoft YaHei',12))
    root.option_add('*TCombobox*Listbox.font', ('Microsoft YaHei',12))
    style.configure('TButton',padding=(9,5),background='#ffffff',bordercolor='#d6dfeb')
    style.map('TButton',background=[('active','#dceafa')])
    style.configure('TNotebook',background=BG,borderwidth=0)
    style.configure('TNotebook.Tab',padding=(8,6))
    style.map('TNotebook.Tab',background=[('selected','#dceafa')],foreground=[('selected','#155ab6')])
    style.configure('TEntry',fieldbackground='white')
    style.configure('TCombobox',fieldbackground='white',padding=3)


class MetricDashboard:
    def __init__(self,parent,app,details_parent=None):
        self.app=app
        self.frame=ttk.Frame(parent)
        self.frame.columnconfigure(0,weight=1)
        self.values={};self.notes={};self.metric_rows=[]
        for i,(key,title,color) in enumerate([
            ('straight','直线度','#1768c4'),
            ('rotation','旋转角','#7154b8'),
            ('perspective','透视差','#b36b15')]):
            card=tk.Frame(self.frame,bg='white',highlightbackground='#d9e2ed',highlightthickness=1)
            card.grid(row=i+1,column=0,sticky='nsew',pady=5,ipady=12)
            self.metric_rows.append(card)
            card.columnconfigure((1,2),weight=1,uniform='metric_content')
            card.rowconfigure(0,weight=1)
            tk.Frame(card,bg=color,width=5).grid(row=0,column=0,sticky='ns')
            tk.Label(card,text=title,bg='white',fg=color,font=('Microsoft YaHei',24,'bold'),anchor='w').grid(row=0,column=1,sticky='w',padx=24,pady=12)
            self.values[key]=tk.StringVar(value='—')
            tk.Label(card,textvariable=self.values[key],bg='white',fg=INK,font=('Microsoft YaHei',38,'bold'),anchor='w').grid(row=0,column=2,sticky='w',padx=(8,18))
            self.notes[key]=tk.StringVar(value='')
            self.frame.rowconfigure(i+1,weight=1,uniform='metric_cards')
        self.scope=tk.StringVar(value='等待输入 · 完整与局部结果分别标识')
        host=details_parent if details_parent is not None else self.frame
        details=ttk.LabelFrame(host,text='完整测量数据',padding=10)
        self.details=details
        if details_parent is not None:
            details.pack(fill='both',expand=True,padx=8,pady=8)
        else:
            details.grid(row=5,column=0,sticky='nsew')
        ttk.Label(details,textvariable=self.scope).pack(anchor='w',pady=(0,8))
        body=ttk.Frame(details)
        body.pack(fill='both',expand=True)
        self.text=tk.Text(body,height=6,wrap='word',bg='#f8fafc',fg=INK,relief='flat',font=('Microsoft YaHei',12))
        scroll=ttk.Scrollbar(body,command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');self.text.pack(fill='both',expand=True)
        self.trace=app.metrics.trace_add('write',self.refresh)
        self.refresh()

    def refresh(self,*_):
        text=self.app.metrics.get()
        self.text.configure(state='normal');self.text.delete('1.0','end');self.text.insert('1.0',text);self.text.configure(state='disabled')
        current=self.app.current
        r=current[0] if current and text.startswith(('完整棋盘格','局部网格')) else None
        if not r or not r.get('detected'):
            for key in ('straight','rotation','perspective'):
                self.values[key].set('—');self.notes[key].set('')
            self.scope.set('几何指标不可用 · 等待当前输入的有效网格')
            return
        self.scope.set(('局部网格 · 仅评价可见区域' if r['measurement_scope']=='partial' else '完整棋盘格')+f"  |  {r['detected_cols']} × {r['detected_rows']} 内角点")
        self.values['straight'].set(f"{r['straightness_rms_px']:.3f} px")
        self.notes['straight'].set(f"P95 {r['straightness_p95_px']:.2f} px · {r['straightness_pct']:.2f}%")
        self.values['rotation'].set(f"{r['rotation_residual_deg']:+.2f}°")
        self.notes['rotation'].set(f"零度误差 {r['rotation_error_deg']:.2f}°")
        self.values['perspective'].set(f"{r['perspective_difference_px']:.2f} px")
        self.notes['perspective'].set('上下、左右对边长度差的较大值')

