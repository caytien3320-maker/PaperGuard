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

    string Python(){return Rel("runtime/python.exe");}
    static object[] Arr(Dict d,string key){
        if(!d.ContainsKey(key))return new object[0];return ((IEnumerable)d[key]).Cast<object>().ToArray();
    }
    TextBlock progress;
    Dict Request(string action,string src,string tpl){
        var r=new Dict{{"action",action},{"input",src},{"template",tpl},{"out",outDir},{"checks",new string[0]},{"privacy","S0"}};
        if(action=="format"||action=="check")r["checks"]=checks.ToArray();
        if(page==0){r["journal"]=journal.Trim();r["guide"]=guide;}
        r["refs"]=l1;r["onlyrefs"]=page==2;r["three"]=page==0&&three;r["square"]=square&&l1;r["snapshot"]=page==0&&snapshot;r["excel"]=excel;
        r["dpi"]=dpi;r["resample"]=resample;r["body_pt"]=body;r["width_mm"]=physical;
        return r;
    }
    Dict Run(Dict req,bool interactive){
        var pi=new ProcessStartInfo(Python(),"-I -B -X utf8 core/main.py bridge"){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)};
        pi.EnvironmentVariables.Remove("PG_SYNTHETIC_DEBUG");
        using(var p=Process.Start(pi)){
            p.BeginErrorReadLine();
            try{p.PriorityClass=ProcessPriorityClass.BelowNormal;}catch(InvalidOperationException){}
            Send(p,Json().Serialize(req));
            string line;
            while((line=p.StandardOutput.ReadLine())!=null){
                var msg=Json().Deserialize<Dict>(line);
                if(msg.ContainsKey("stage")){
                    if(interactive){
                        Dispatcher.Invoke(new Action(()=>{status=Get(msg,"stage");if(progress!=null)progress.Text=currentName+"     "+status;}));
                        gate.WaitOne();
                    }
                    Send(p,interactive&&cancelled?"stop":"run");
                }else{
                    p.WaitForExit(10000);return msg;
                }
            }
            throw new Exception("无法读取本地处理结果，请检查运行环境。");
        }
    }
    void Send(Process p,string s){
        var data=new UTF8Encoding(false).GetBytes(s+"\n");p.StandardInput.BaseStream.Write(data,0,data.Length);p.StandardInput.BaseStream.Flush();
    }
    string ForResume(string title){
        var d=new Microsoft.Win32.OpenFileDialog{Title=title,Filter="本地文件|*.docx;*.json;*.pdf",DereferenceLinks=false};
        return d.ShowDialog(this)==true?d.FileName:"";
    }
    async void Start(string action){
        if(busy)return;
        bool two=action=="compare"||((action=="format"||action=="journal")&&(page==2||templates.Any()));
        var list=(action=="inspect"&&page!=5)?templates:sources;
        if(list.Count==0){Pick(action=="inspect"&&page!=5);return;}
        if(two && templates.Count==0){Pick(true);return;}
        if(action=="check"&&checks.Count==0){Notice("请先选择检查项。");return;}
        if(action=="export"&&testDir==null && MessageBox.Show(this,resample?"按指定目标插值另存图件，不会增加真实细节。确认继续？":"另存完整原图，可能包括元数据和裁剪区外的内容。确认继续？","确认另存",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
        var jobs=new List<Dict>();
        foreach(var src in list){
            if(two){foreach(var tpl in templates)jobs.Add(Request(action,src,tpl));}
            else jobs.Add(Request(action,src,null));
        }
        if(action=="resume"){
            string manuscript=ForResume("请选取任务的原始 DOCX 供指纹核验");if(manuscript=="")return;
            string tpl=ForResume("请选择任务的原模板，未使用模板请点取消");
            jobs[0]["original"]=manuscript;jobs[0]["template"]=tpl;
        }
        if(jobs.Count>1&&testDir==null&&MessageBox.Show(this,"将按顺序处理 "+jobs.Count+" 项任务。继续？","本地批量任务",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
        busy=true;cancelled=false;gate.Set();currentName="";status="正在启动本地程序";Draw();selected=null;
        int i=0;
        foreach(var job in jobs){
            if(cancelled)break;
            currentName=String.Format("{0} / {1}",++i,jobs.Count);
            try{selected=await Task.Run(()=>Run(job,true));}
            catch(Exception e){selected=new Dict{{"ok",false},{"summary",e.Message}};}
            selected["name"]=Path.GetFileName(Get(job,"input"));selected["original"]=Get(job,"input");selected["action"]=action;
            if(action!="inspect"&&(action!="journal"||jobs.Count>1))history.Add(selected);
        }
        busy=false;
        if(jobs.Count>1)Go(6);else{view=selected==null?"":"report";Draw();}
    }
    void ProgressPage(){
        var s=Add(area,Stack());s.VerticalAlignment=VerticalAlignment.Center;s.MaxWidth=470;
        if(status=="正在查询公开投稿要求"){
            Add(s,Txt(status,23,fg,true)).TextAlignment=TextAlignment.Center;
            Add(s,Txt("S1    ·    只请求已确认的官网页面，限时 15 秒",13,dim),Pad(0,12)).TextAlignment=TextAlignment.Center;
            Add(s,new ProgressBar{Height=4,IsIndeterminate=true,Foreground=Ink(rust),Background=Ink(edge)},Pad(0,20));
            return;
        }
        Add(s,(FrameworkElement)Icon("mark",54,rust));
        Add(s,Txt("正在本机处理",25,fg,true),Pad(0,12,0,14)).TextAlignment=TextAlignment.Center;
        progress=Add(s,Txt(currentName+"   "+status,14,dim));progress.TextAlignment=TextAlignment.Center;
        Add(s,new ProgressBar{Height=4,IsIndeterminate=true,Foreground=Ink(rust),Background=Ink(edge)},Pad(0,22,0,22));
        var row=Add(s,Stack(true));row.HorizontalAlignment=HorizontalAlignment.Center;
        Add(row,Btn(gate.WaitOne(0)?"在下一步暂停":"继续处理",()=>{if(gate.WaitOne(0))gate.Reset();else gate.Set();Draw();},null,false,true));
        Add(row,Btn("取消",()=>{cancelled=true;gate.Set();progress.Text="正在等待当前安全步骤结束";}),Pad(12));
    }
    void Report(){
        bool ok=Get(selected,"ok")=="True";
        var s=Sheet(Get(selected,"summary"),Get(selected,"name")+"    /    S0 本地模式");
        var bar=Add(s,new WrapPanel(),Pad(0,0,0,14));string folder=Get(selected,"folder"),file=Get(selected,"result");
        if(ok&&Get(selected,"action")=="journal"){JournalReport(s,bar);return;}
        if(folder!=""){
            Add(bar,Btn("打开成果目录",()=>Process.Start(new ProcessStartInfo("explorer.exe","\""+folder+"\""){UseShellExecute=false}),"folder",true),Pad(0,0,10,7));
            if(file!="")Add(bar,Btn("排版前后对照",()=>Pair(Get(selected,"original"),file),"view",false,true),Pad(0,0,10,7));
        }
        if(ok&&Get(selected,"official")!="")Add(bar,Btn("查看官网",OpenGuide,"template",false,true),Pad(0,0,10,7));
        if(ok&&Get(selected,"action")=="profile"&&folder!="")Add(bar,Btn("收藏到本地",()=>Pin(folder),"sample",false,true),Pad(0,0,10,7));
        if(ok&&Get(selected,"action")=="profile"&&folder!="")Add(bar,Btn("使用此方案排版",()=>{Go(0);sources.Clear();templates=new List<string>{Path.Combine(folder,"模板规则.json")};Draw();},"template",false,true));
        if(ok&&Get(selected,"action")=="inspect"&&page!=5)Add(bar,Btn("使用此模板",()=>{view="";Draw();},"tick",true));
        if(!ok)Add(s,Txt("未生成正式排版稿。请检查输入格式和本地权限。",13,dim));
        if(ok&&file!=""&&selected.ContainsKey("submission")){
            var plan=selected["submission"] as Dict;
            if(plan!=null&&Get(plan,"output_columns")=="1")ColumnSummary(s,plan);
        }
        var lines=Arr(selected,"lines");
        foreach(var a in lines.Skip(Get(selected,"action")=="inspect"?0:1)){
            string l=Convert.ToString(a);
            if(file!=""&&(l.StartsWith("S0 本地处理")||l.StartsWith("文件指纹")||l.StartsWith("作者原稿")||l.StartsWith("样刊 PDF")||l.StartsWith("样刊双栏")||l.StartsWith("共 ")&&l.Contains("呈通栏")||l.StartsWith("正文在相同")||l.StartsWith("作者稿建议")||l==Get(selected,"official")))continue;
            if(l.StartsWith("#")){Hr(s,14,0);Heading(s,l.Substring(1));}
            else {var t=Add(s,Txt(l,13.4,fg),Pad(0,3,0,6));t.LineHeight=22;}
        }
    }
    string beforeLabel,afterLabel;Dict a1,a2;
    async void Pair(string a,string b){
        if(a==null||b==null){Notice("请先选择两份 DOCX 文件。");return;}
        if(!b.EndsWith(".docx",StringComparison.OrdinalIgnoreCase)){Notice("规则方案可点击“解析模板”查看。");return;}
        beforeLabel=Path.GetFileName(a);afterLabel=Path.GetFileName(b);busy=true;status="正在生成本地预览";currentName="";cancelled=false;gate.Set();Draw();
        try{
            a1=await Task.Run(()=>Run(Request("preview",a,null),true));
            a2=await Task.Run(()=>Run(Request("preview",b,null),true));
            if(Get(a1,"ok")!="True"||Get(a2,"ok")!="True")throw new Exception("预览不可用，请检查文件格式。");
            view="double";
        }catch(Exception e){Notice(e.Message);}finally{busy=false;Draw();}
    }
    void DoubleView(){
        var dock=Add(area,new DockPanel());var header=Columns(0,-1,0);DockPanel.SetDock(header,Dock.Top);dock.Children.Add(header);
        Cell(header,Btn("返回",()=>{view=selected!=null&&Get(selected,"result")!=""?"report":"";Draw();},"back"),0);
        Cell(header,Txt("段落预览   /   浅色标记同序段落的文字差异，不代表实际分页",12.5,dim),1,Pad(9,0,10));
        var sync=Cell(header,Toggle("同步滚动",true,x=>{}),2);
        var col=Columns(-1,15,-1);col.Margin=Pad(0,15);dock.Children.Add(col);
        ScrollViewer[] scroll=new ScrollViewer[2];
        object[][] sets={Arr(a1,"preview"),Arr(a2,"preview")};string[] labels={beforeLabel,afterLabel};
        for(int k=0;k<2;k++){
            var v=new DockPanel();Cell(col,Box(v,panel,12,edge,new Thickness(10)),k*2);
            var title=Txt(labels[k],13,dim,true);title.Margin=Pad(10,5,10,13);DockPanel.SetDock(title,Dock.Top);v.Children.Add(title);
            var s=Stack();s.Margin=Pad(13,12,13,15);
            var sv=scroll[k]=new ScrollViewer{Content=s,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};v.Children.Add(sv);
            for(int i=0;i<sets[k].Length;i++){
                Dict el=(Dict)sets[k][i];bool diff=i>=sets[1-k].Length||Get(el,"text")!=Get((Dict)sets[1-k][i],"text");
                string font=Get(el,"font");if(!new[]{"宋体","黑体","仿宋","楷体","微软雅黑"}.Contains(font))font="Microsoft YaHei UI";
                double size;Double.TryParse(Get(el,"size"),NumberStyles.Any,CultureInfo.InvariantCulture,out size);
                var p=Txt(Get(el,"text"),Math.Max(12,Math.Min(24,size*1.16)),fg,Get(el,"bold")=="True",font);
                if(Get(el,"center")=="True")p.TextAlignment=TextAlignment.Center;
                p.ToolTip=Get(el,"label")+"  "+Get(el,"font")+" "+Get(el,"size")+" pt";
                Add(s,Box(p,diff?tag:panel,3,null,new Thickness(5)),Pad(0,0,0,6));
            }
        }
        bool linking=false;
        for(int j=0;j<2;j++){int z=j;scroll[z].ScrollChanged+=(s,e)=>{
            if(sync.IsChecked!=true||linking||Math.Abs(e.VerticalChange)<0.01)return;
            linking=true;
            var x=scroll[z];var y=scroll[1-z];double dest=x.VerticalOffset/Math.Max(1,x.ScrollableHeight)*y.ScrollableHeight;
            if(Math.Abs(y.VerticalOffset-dest)>1)y.ScrollToVerticalOffset(dest);linking=false;
        };}
    }

}}
