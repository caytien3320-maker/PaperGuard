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

    void Heading(Panel s,string msg){Add(s,Txt(msg,14,fg,true),Pad(0,15,0,10));}
    CheckBox Toggle(string text,bool val,Action<bool> set){
        var b=new CheckBox{Content=Txt(text,13.5,fg),VerticalContentAlignment=VerticalAlignment.Center,IsChecked=val,Padding=Pad(6,0),Margin=Pad(0,7,0,7),Cursor=Cursors.Hand};
        b.Click+=(x,e)=>set(b.IsChecked==true);return b;
    }
    void Pills(Panel s,string[] opts,string current,Action<int> set){
        var row=Add(s,new WrapPanel());
        for(int i=0;i<opts.Length;i++){
            int k=i;bool on=opts[k]==current;
            Add(row,Tap(Txt(opts[i],13,on?rust:fg,on),()=>{set(k);Draw();},on?tag:panel,hover,9,Pad(13,8,13,8),on?rust:edge),Pad(0,0,9,9));
        }
    }
    void SavePrefs(){
        if(testDir==null){
            EnsurePrivate(privateRoot);
            var rec=new Dict{{"owner","PaperGuard-1"},{"theme",theme},{"scale",scale},{"dpi",dpi},{"checks",checks.ToArray()},{"mode",mode}};
            if(File.Exists(prefsPath)){
                if(Get(Json().Deserialize<Dict>(File.ReadAllText(prefsPath)),"owner")!="PaperGuard-1"||File.GetAttributes(prefsPath).HasFlag(FileAttributes.ReparsePoint))throw new Exception("拒绝覆盖非本工具偏好文件。");
            }
            File.WriteAllText(prefsPath,Json().Serialize(rec),new UTF8Encoding(false));
        }
    }
    void LoadPrefs(){
        if(testDir!=null || !File.Exists(prefsPath))return;
        try{
            if(File.GetAttributes(prefsPath).HasFlag(FileAttributes.ReparsePoint))return;
            var d=Json().Deserialize<Dict>(File.ReadAllText(prefsPath));
            if(Get(d,"owner")!="PaperGuard-1")return;
            theme=Math.Max(0,Math.Min(3,Convert.ToInt32(d["theme"])));scale=Math.Max(.9,Math.Min(1.15,Convert.ToDouble(d["scale"])));
            dpi=Convert.ToInt32(d["dpi"]);mode=Get(d,"mode");
            checks=new HashSet<string>(((IEnumerable)d["checks"]).Cast<string>().Intersect(keys));pack="自定义";
        }catch{}
    }
    void Options(){
        var s=Sheet("检查选项","只生成本地提示。勾选更多项目不会授予联网或改写正文的权限。");
        if(page!=3){
            Pills(s,packs,pack,i=>Preset(i));
            var all=Stack();Add(s,Box(all,panel,13,edge,Pad(18,13,18,13)));
            var title=Add(all,Columns(-1,0,0));Cell(title,Txt("本地规则检查",14,fg,true),0);
            Cell(title,Btn("全选",()=>{pack="自定义";checks=new HashSet<string>(keys);Draw();},null,false,false,rust,13,9,4),1);
            Cell(title,Btn("清空",()=>{pack="自定义";checks.Clear();Draw();},null,false,false,dim,13,9,4),2);
            Hr(all);
            var grid=Add(all,new System.Windows.Controls.Primitives.UniformGrid{Columns=4});
            foreach(string k in keys){string key=k;Add(grid,Toggle(names[Array.IndexOf(keys,k)],checks.Contains(k),v=>{pack="自定义";if(v)checks.Add(key);else checks.Remove(key);Draw();}));}
            Add(s,Txt("使用本地规则提供线索，语义审稿与论文联网核真未启用。PDF 仅核查可提取信息。",12.2,dim),Pad(0,10));
            if(page==0||page==2){
                Heading(s,"允许的版式操作");
                Add(s,Toggle("L1  根据明确模板示例整理已有文献格式",l1,v=>{l1=v;if(!v)square=false;Draw();}));
                if(l1)Add(s,Toggle("文献编号明确采用 [1] 样式，不改正文引文",square,v=>square=v));
                if(page==0)Add(s,Toggle("将普通表格设置为三线表（首行按表头处理）",three,v=>three=v));
                if(page==0)Add(s,Toggle("保存本地恢复快照（额外保留原稿和规则）",snapshot,v=>snapshot=v));
            }
        }
        if(page==3||checks.Contains("figures")){
            Heading(s,"目标分辨率");
            int[] vals={150,300,450,600,900,1200};
            Pills(s,vals.Select(v=>v+" DPI").ToArray(),dpi+" DPI",i=>dpi=vals[i]);
            if(page==3){
                Heading(s,"独立图片最终宽度（毫米）");
                Add(s,Txt("DOCX 中的图片以实际排版尺寸为准。独立图件插值前需要设置宽度。",13,dim),Pad(0,0,0,10));
                double[] ws={0,50.8,80,85,90,101.6,120,150,170};
                Pills(s,ws.Select(v=>v==0?"未指定":v.ToString()).ToArray(),physical==0?"未指定":physical.ToString(),i=>physical=ws[i]);
                Add(s,Toggle("另存时插值重采样。不会增加真实细节，不替换文稿中的图片。",resample,v=>resample=v));
            }
        }
        Add(s,Toggle("另存 Excel 专项清单",excel,v=>excel=v));
        if(page==0&&mode=="专家排版"){
            Heading(s,"正文统一字号");
            string[] sizes={"跟随模板","10.5 pt","11 pt","12 pt","14 pt","16 pt"};
            double[] values={0,10.5,11,12,14,16};
            Pills(s,sizes,sizes[Array.IndexOf(values,body)],i=>body=values[i]);
        }
        var bottom=Add(s,Stack(true),Pad(0,16,0,10));
        Add(bottom,Btn("完成选择",()=>{view="";Draw();},"tick",true));
        Add(bottom,Btn("保存为常用方案",()=>{SavePrefs();Notice("已保存检查组合、主题、字号缩放、模式和 DPI。额外授权不保存。");}),Pad(10));
    }
    void Modes(){
        var s=Sheet("选择排版模式","三种模式都保留原始文件，并执行内容结构核对。");
        string[] desc={"套用模板和保护原文，不做可选的专项检查。","保留当前检查选择。套用明确样式，未识别项目写入报告。","可指定正文字号、文献编号、表格与独立检查项目。"};
        int i=0;foreach(string q in new[]{"快速排版","标准排版","专家排版"}){
            var v=Stack();Add(v,Txt(q,16,q==mode?rust:fg,true));Add(v,Txt(desc[i++],13,dim),Pad(0,8));
            Add(s,Tap(v,()=>{mode=q;body=0;if(q=="快速排版"){Preset(0);three=square=false;}else if(q=="标准排版"&&checks.Count==0)Preset(1);view=q=="专家排版"?"options":"";Draw();},panel,hover,13,new Thickness(20),mode==q?rust:edge),Pad(0,0,0,13));
        }
    }
    void Settings(){
        var s=Sheet("偏好设置","保存在这台电脑。论文名称、路径和修改授权不会写入个人偏好。");
        Heading(s,"外观");
        string[] names={"暖白","明亮","深色","跟随系统"};
        Pills(s,names,names[theme],i=>theme=i);
        Heading(s,"界面缩放");
        Pills(s,new[]{"90%","100%","110%"},Math.Round(scale*100)+"%",i=>{scale=.9+.1*i;MinWidth=942*scale;MinHeight=688*scale;});
        Heading(s,"成果目录");
        Add(s,Txt(outDir,13,dim));var dir=Add(s,Btn("选择文件夹",ChooseOut,"folder",false,true),Pad(0,12));dir.HorizontalAlignment=HorizontalAlignment.Left;
        Heading(s,"本机环境");
        Add(s,Txt((File.Exists(Python())?"已找到 Python 执行器":"执行器缺失")+"     /     "+(File.Exists(Rel("core/main.py"))?"本地核心已就位":"本地核心缺失")+"     /     无需登录",13,dim));
        Add(s,Txt("原生文稿 PDF 导出需要另行确认离线环境，详见本地说明。公开指南仅在单次同意后查询，外部模型停用。",13,dim),Pad(0,9,0,15));
        Hr(s);
        var actions=Add(s,Stack(true),Pad(0,13));
        Add(actions,Btn("保存偏好",()=>{SavePrefs();Notice("已保存。");},"tick",true));
        Add(actions,Btn("恢复默认",()=>{theme=0;scale=1;dpi=300;mode="标准排版";Preset(1);SavePrefs();Draw();}),Pad(9));
        Add(actions,Btn("隐私说明",()=>Go(8),"shield"));
    }
    void Privacy(){
        var s=Sheet("本地模式","S0   /   文件由本机程序读取，论文与预览不需要送进对话。");
        string[][] sections={new[]{"文件与原稿","只处理主动选择的本地材料。每次建立单独成果目录。保留原稿，按字与对象映射核对排版副本，公式与动态引用采用保护性跳过。"},
            new[]{"网络与模型","默认不联网。在投稿方案中，单次同意后可访问官网，或用确认过的公开刊名搜索。浏览器会使用自身的网络与历史设置。文档处理进程拦截 Python 网络与外部命令，并拒绝宏和活动外链。应用未提供系统级网络沙箱，也不监测电脑的全部流量。"},
            new[]{"私密文件","请使用非同步的本地文件夹。报告、图件和快照也可能包含论文内容。任务记录只在当前会话显示，关闭不会删除用户已保存的文件。"},
            new[]{"结果与限制","检查仅辅助复核。未对所有分页和第三方插件进行动态验证。请打开排版副本核对页面、题注、目录页码与公式，确认后再提交。"}};
        foreach(var section in sections){Heading(s,section[0]);var text=Add(s,Txt(section[1],14,dim),Pad(0,0,0,15));text.LineHeight=24;}
        Add(s,Btn("回到排版工作台",()=>Go(0),"back",true)).HorizontalAlignment=HorizontalAlignment.Left;
    }
    void Records(){
        var s=Sheet("本次任务","只显示本次启动后的记录。关闭软件后不保留路径历史。");
        if(history.Count==0){Add(s,Txt("还没有任务。可以载入一组示例，看看排版和核验结果。",14,dim),Pad(0,15,0,15));
            Add(s,Btn("载入示例",()=>{Go(0);Example();},"sample",true)).HorizontalAlignment=HorizontalAlignment.Left;}
        foreach(var obj in history.AsEnumerable().Reverse()){
            var r=Stack();Add(r,Txt(Get(obj,"name"),15,fg,true));Add(r,Txt(Get(obj,"summary"),13,dim),Pad(0,6));
            Add(s,Tap(r,()=>{selected=obj;view="report";Draw();},panel,hover,12,new Thickness(17),edge),Pad(0,0,0,10));
        }
    }

    void EnsurePrivate(string path){
        for(var d=new DirectoryInfo(path);d!=null;d=d.Parent){
            if(d.FullName.StartsWith(@"\\")||(d.Exists && d.Attributes.HasFlag(FileAttributes.ReparsePoint)))throw new Exception("本地文件夹不可用。");
        }
        Directory.CreateDirectory(path);
    }
    string LibraryRoot(){return Path.Combine(testDir??privateRoot,"方案库");}
    void Pin(string folder){
        string file=Path.Combine(folder,"模板规则.json");
        string lib=LibraryRoot();EnsurePrivate(lib);
        if(!File.Exists(file)||File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint)||new FileInfo(file).Length>1000000)throw new Exception("未找到可收藏的规则。");
        string code=DateTime.Now.ToString("yyyy-MM-dd HH-mm-ss");
        File.Copy(file,Path.Combine(lib,"方案 "+code+".json"),false);
        view="library";Draw();
    }
    void Library(){
        var s=Sheet("收藏的模板规则","按保存时间列出。可在文件夹里重命名方案、备份或移除。此页只展示规则文件名。");
        string path=LibraryRoot();
        var btn=Add(s,Btn("打开方案文件夹",()=>{EnsurePrivate(path);Process.Start(new ProcessStartInfo("explorer.exe","\""+path+"\""){UseShellExecute=false});},"folder",false,true),Pad(0,2,0,18));
        btn.HorizontalAlignment=HorizontalAlignment.Left;
        if(!Directory.Exists(path)||File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint))return;
        var files=Directory.GetFiles(path,"*.json").OrderByDescending(f=>File.GetLastWriteTime(f)).Take(150).ToArray();
        if(files.Length==0)Add(s,Txt("保存模板规则后，在结果页选择“收藏到本地”。",13,dim));
        foreach(string raw in files){
            string f=raw;var r=Columns(-1,0,0);Cell(r,Txt(Path.GetFileNameWithoutExtension(f),14,fg,true),0);
            Cell(r,Btn("查看",()=>{page=0;templates=new List<string>{f};Start("inspect");},"view"),1);
            Cell(r,Btn("使用",()=>{Go(0);sources.Clear();templates=new List<string>{f};Draw();},"tick",true),2);
            Add(s,Box(r,panel,12,edge,Pad(15,9,15,9)),Pad(0,0,0,9));
        }
    }

}}
