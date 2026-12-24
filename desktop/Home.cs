using System;
using System.Linq;
using System.Collections.Generic;
using System.Collections;
using System.IO;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using System.Web.Script.Serialization;
using System.Text;
using System.Globalization;
using Path=System.IO.Path;
using File=System.IO.File;
using Color=System.Windows.Media.Color;
using Brush=System.Windows.Media.Brush;
using Rect=System.Windows.Rect;
using Point=System.Windows.Point;
using Dict=System.Collections.Generic.Dictionary<string,object>;
using Forms=System.Windows.Forms;
namespace PaperGuard {
partial class Desk : Window {

    Grid area;int page=0;string view="",mode="标准排版";
    List<string> sources=new List<string>(),templates=new List<string>();
    List<Dict> history=new List<Dict>();
    static string privateRoot=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"PaperGuard");
    string outDir=Path.Combine(privateRoot,"本地成果");string testDir=null;
    bool three=false,snapshot=false,excel=false,l1=true,square=false,resample=false;
    int dpi=300; double body=0,physical=0;
    string[] keys={"headings","captions","links","references","figures","table","equation","language","data","statistics","logic","review","integrity","submission","blind","cfd"};
    string[] names={"标题层级","图表题注","交叉引用","文献核对","图片 DPI","表格检查","公式符号","语言提示","数据一致性","统计提示","论证结构","模拟初审","诚信线索","投稿材料","盲审风险","CFD 专项"};
    HashSet<string> checks=new HashSet<string>();
    string[] packs={"纯排版","基础检查","毕业论文","期刊投稿","科研质量","模拟初审","科研诚信","自定义"};
    string pack="基础检查";
    string currentName="";string status="";
    Dict selected;
    volatile bool busy=false,cancelled=false;
    ManualResetEvent gate=new ManualResetEvent(true);
    readonly string prefsPath=Path.Combine(privateRoot,"个人偏好.json");
    void Preset(int n){
        int[][] flags={new int[]{},new[]{0,1,2,3,4},new[]{0,1,2,3,4,5,6,7,14},new[]{0,1,2,3,4,13},new[]{1,4,5,6,8,9,15},new[]{0,3,10,11},new[]{3,8,12},new int[]{}};
        if(n!=7)checks=new HashSet<string>(flags[n].Select(i=>keys[i]));
        pack=packs[n];
    }
    void Reset(){if(busy)return;sources.Clear();templates.Clear();journal="";guide="";ForgetSuggestion();Preset(1);page=0;selected=null;three=snapshot=excel=square=resample=false;l1=true;view="";mode="标准排版";body=physical=0;dpi=300;LoadPrefs();Draw();}
    void Go(int n){
        if(busy)return;
        if(page!=n){resample=false;physical=0;square=false;three=false;snapshot=false;selected=null;}
        if(n!=page){
            if(n==9 || (n!=1 && n!=3 && sources.Any(f=>!f.EndsWith(".docx",StringComparison.OrdinalIgnoreCase))))sources.Clear();
            if(n==4 || page==4){templates.Clear();ForgetSuggestion();}
            if(n==9 || !sources.Any()){journal=guide="";ForgetSuggestion();}
        }
        page=n;view="";Draw();
    }
    void Draw(){
        Root();
        if(busy){ProgressPage();return;}
        switch(view){
            case "library":Library();return;
            case "options":Options();return;
            case "mode":Modes();return;
            case "report":Report();return;
            case "double":DoubleView();return;
        }
        if(page==6){Records();return;}
        if(page==7){Settings();return;}
        if(page==8){Privacy();return;}
        Home();
    }
    StackPanel Sheet(string title,string caption,double w=704){
        var sv=Add(area,new ScrollViewer{VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        var s=Stack();s.MaxWidth=w;s.Margin=Pad(5,25,7,28);sv.Content=s;
        if(view!=""){
            var back=Add(s,Btn("返回",()=>{view="";Draw();},"back",false,false,dim,13,6,6),Pad(0,0,0,15));back.HorizontalAlignment=HorizontalAlignment.Left;
        }
        Add(s,Txt(title,27,fg,true,"Microsoft YaHei UI"));
        Add(s,Txt(caption,13,dim),Pad(0,10,0,22));
        return s;
    }
    void Home(){
        string[] hdr={"准备好投稿了吗？","从一次检查开始","整理参考文献","检查图片清晰度","对比论文版本","提取模板规则","","","","从快照恢复"};
        string[] desc={"从原稿或样刊识别期刊，按投稿要求生成单栏 Word 副本。","按需选择检查项目，生成独立报告。","按模板整理已有文献，保留引文与动态域。","按实际印刷尺寸计算分辨率，原图保持不变。","逐段核对内容、表格、公式与嵌入资源。","只保存版式参数，使用时可直接选择规则文件。","","","","从已保存的原稿与规则重新开始，恢复时关闭额外授权。"};
        string[] cta={"生成单栏稿","开始检查","整理文献","检查图片","开始对比","保存规则","","","","恢复排版"};
        var sv=Add(area,new ScrollViewer{VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalContentAlignment=VerticalAlignment.Center});
        var all=Stack();all.MaxWidth=692;all.VerticalAlignment=VerticalAlignment.Center;all.Margin=Pad(8,12,8,51);sv.Content=all;
        var head=Add(all,Stack(true));head.HorizontalAlignment=HorizontalAlignment.Center;
        Add(head,(FrameworkElement)Icon("mark",46,rust),Pad(0,0,16,1));
        Add(head,Txt(hdr[page],34,fg,true,"Noto Serif SC,SimSun"));
        var descT=Add(all,Txt(desc[page],14,dim),Pad(0,13,0,32));descT.TextAlignment=TextAlignment.Center;
        var inner=Stack();
        var card=Add(all,Box(inner,panel,19,edge,Pad(12,12,12,12)));
        card.Effect=new System.Windows.Media.Effects.DropShadowEffect{ShadowDepth=3,BlurRadius=16,Opacity=0.066,Direction=270,Color=Colors.Black};
        FileRow(inner,false);
        if(page==0||page==2||page==4){Hr(inner,3,3);FileRow(inner,true);}
        if(page==0){Hr(inner,3,5);JournalRow(inner);}
        Hr(inner,8,12);
        var toolbar=Add(inner,Columns(-1,0),Pad(4,0,3,2));
        var left=Cell(toolbar,Stack(true),0);
        if(page==0||page==2)Add(left,Btn(mode,()=>{view="mode";Draw();},"options",false,false,dim,13,10,9));
        if(page==0||page==1||page==2||page==3)
            Add(left,Btn(page==3?dpi+" DPI":page==1?pack+"  "+checks.Count:"检查选项  "+checks.Count,()=>{view="options";Draw();},page==3?"options":"check",false,false,dim,13,10,9));
        if(page==3)Add(left,Btn("另存图件",()=>Start("export"),"download",false,false,dim,13,10,9));
        if(page==4)Add(left,Btn("并排预览",()=>Pair(sources.FirstOrDefault(),templates.FirstOrDefault()),"view"));
        if(page==5)Add(left,Btn("解析预览",()=>Start("inspect"),"view"));
        var act=Stack(true);Add(act,Txt(cta[page],14,"#FFFFFF",true));Add(act,(FrameworkElement)Icon("arrow",17,"#FFFFFF"),Pad(11,0));
        var submit=Cell(toolbar,Tap(act,()=>Start(new[]{"format","check","format","figures","compare","profile","","","","resume"}[page]),bg=="#1D2625"?"#357D70":rust,"#1B574D",11,Pad(18,11,18,11)),1);
        submit.Name="SubmitButton";
        var hints=Add(all,Stack(true),Pad(0,18));hints.HorizontalAlignment=HorizontalAlignment.Center;
        if(page!=9){
            Add(hints,Btn(page==0?"试用双栏样刊":"试用示例",Example,"sample",false,false,dim,12.8,11,7));
            if(page==0)Add(hints,Btn(guide==""?"导入官网指南":"更换指南",PickGuide,"template",false,false,dim,12.8,11,7));
            if(page==2)Add(hints,Btn("解析模板",()=>Start("inspect"),"template",false,false,dim,12.8,11,7));
            if(page==2||(page==0&&templates.Any(t=>t.EndsWith(".docx",StringComparison.OrdinalIgnoreCase))))Add(hints,Btn("预览对照",()=>Pair(sources.FirstOrDefault(),templates.FirstOrDefault()),"view",false,false,dim,12.8,11,7));
        }
        Add(hints,Btn("输出位置",ChooseOut,"folder",false,false,dim,12.8,11,7));
        if(sources.Any()){
            var loc=Add(all,Txt("保存到   "+(testDir==null?outDir:"本机示例成果目录"),11.5,dim),Pad(0,10));loc.TextAlignment=TextAlignment.Center;
        }
        if(templates.Any(t=>t.EndsWith(".pdf",StringComparison.OrdinalIgnoreCase))){var note=Add(all,Txt("样刊只提供排版线索，投稿副本统一为单栏。",12.5,dim),Pad(0,14));note.TextAlignment=TextAlignment.Center;}
        if(page==5){
            var library=Add(all,Btn("已收藏的规则",()=>{view="library";Draw();},"box",false,true),Pad(0,12));
            library.HorizontalAlignment=HorizontalAlignment.Center;
        }
        if(page==3||page==1||page==2||page==9||page==5){
            string note=page==3?"单独图片请在 DPI 选项中填写印刷宽度。导出的原图可能含元数据和裁剪外的内容。":page==1?"规则检查只提示问题。语义审稿和真实性核验需额外能力。":page==2?"L1 仅调整文末条目的明确样式、编号外观和 DOI 前缀。":page==9?"选择原快照目录下的“恢复.json”，记录与源文件必须完整。":"规则以 JSON 文件保存在本地成果目录，可用于后续排版。";
            var t=Add(all,Txt(note,12.3,dim),Pad(0,18));t.TextAlignment=TextAlignment.Center;
        }
    }
    string Filter(bool b){
        if(b && page!=4)return "期刊样刊或排版模板|*.docx;*.json;*.pdf";
        if(page==9)return "恢复记录|*.json";
        if(page==5)return "排版模板|*.docx;*.pdf";
        if(page==1)return "论文|*.docx;*.pdf";
        if(page==3)return "论文或图片|*.docx;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp";
        return "可编辑文稿|*.docx";
    }
    void SelectFiles(bool b,string[] files){
        if(files==null || files.Length==0)return;
        string[] choices=Filter(b).Split('|')[1].ToLowerInvariant().Replace("*","").Split(';');
        if(files.Any(x=>!choices.Contains(Path.GetExtension(x).ToLowerInvariant())||x.StartsWith(@"\\")||x.StartsWith("//"))){Notice("请选择支持的本地文件。  "+Filter(b).Split('|')[1]);return;}
        if(page==4||page==9)files=files.Take(1).ToArray();
        if(b)templates=files.ToList();else {if(page==0 && sources.Any()){guide="";journal="";}sources=files.ToList();resample=false;physical=0;} selected=null;
        ForgetSuggestion();Draw();if(page==0)Suggest();
    }
    void Pick(bool b){
        var d=new Microsoft.Win32.OpenFileDialog{Filter=Filter(b),Multiselect=page!=9&&page!=4,CheckFileExists=true,AddExtension=false,DereferenceLinks=false};
        if(d.ShowDialog(this)==true)SelectFiles(b,d.FileNames);
    }
    void FileRow(StackPanel parent,bool second){
        var files=second?templates:sources;
        bool ready=files.Any();bool tpl=second||page==5;
        string title=second?(page==4?"新版论文":"排版模板"):page==9?"恢复记录":page==5?"排版模板":page==4?"原始论文":page==3?"论文或图片":"论文原稿";
        string caption=second&&page!=4?"DOCX、PDF 样刊或规则方案":page==5?"DOCX 或文字版 PDF 规范":page==9?"JSON":page==1?"DOCX 或 PDF":page==3?"DOCX、PNG、JPG、TIFF 等":"DOCX";
        if(page==0){
            title=second?"期刊样刊或模板  ·  可选":"论文原稿";
            caption=second?"双栏 PDF、Word 模板或规则文件":"可编辑的 Word 文档";
        }
        var r=Columns(0,-1,0,0);
        Cell(r,Box(Icon(tpl?"template":"file",23,tpl?(bg=="#1D2625"?"#E5AA84":"#AB633E"):blue),tpl?(bg=="#1D2625"?"#49372B":"#F8EDE5"):tint,10,null,new Thickness(10)),0,Pad(0,0,15));
        var desc=Cell(r,Stack(),1);desc.VerticalAlignment=VerticalAlignment.Center;
        var l=Add(desc,Txt(ready?Path.GetFileName(files[0])+(files.Count>1?"  等 "+files.Count+" 个":""):title,15,fg,true));
        l.TextWrapping=TextWrapping.NoWrap;l.TextTrimming=TextTrimming.CharacterEllipsis;
        Add(desc,Txt(ready?title+"   ·   已选择":"拖入文件，或点击选择   ·   "+caption,12.4,dim),Pad(0,5,0,0));
        Cell(r,Txt(ready?"更换":"选择文件",13,ready?green:dim),2,Pad(12,0,8,0));
        Cell(r,(FrameworkElement)Icon(ready?"tick":"add",16,ready?green:dim),3);
        var strip=Add(parent,Columns(-1,0));
        var b=Cell(strip,Tap(r,()=>Pick(second),"Transparent",bg,12,Pad(13,13,15,13)),0);
        if(page==0&&ready&&second)Cell(strip,Btn("移除",()=>{templates.Clear();selected=null;ForgetSuggestion();Draw();Suggest();},null,false,false,dim,12,7,8),1);
        b.AllowDrop=true;
        b.DragOver+=(s,e)=>{e.Effects=e.Data.GetDataPresent(DataFormats.FileDrop)?DragDropEffects.Copy:DragDropEffects.None;e.Handled=true;};
        b.Drop+=(s,e)=>{e.Handled=true; SelectFiles(second,e.Data.GetData(DataFormats.FileDrop) as string[]);};
    }
    void Example(){
        if(page==0){
            journal=guide="";SelectFiles(false,new[]{Rel("examples/单栏原稿.docx")});
            SelectFiles(true,new[]{Rel("examples/双栏样刊.pdf")});return;
        }
        SelectFiles(false,new[]{Rel(page==5?"examples/示例模板.docx":"examples/合成论文.docx")});
        if(page==4||page==0||page==2)SelectFiles(true,new[]{Rel("examples/示例模板.docx")});
    }
    void ChooseOut(){
        using(var d=new Forms.FolderBrowserDialog{Description="选择非同步的本地输出目录",SelectedPath=Directory.Exists(outDir)?outDir:root}){
            if(d.ShowDialog()==Forms.DialogResult.OK){outDir=d.SelectedPath;Draw();}
        }
    }

}}
