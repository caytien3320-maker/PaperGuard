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

    string journal="",guide="",suggestion="";
    const string BlankHint="从文件识别，或填写刊名、简称、ISSN";
    TextBlock journalHint;
    int generation=0;
    void ForgetSuggestion(){generation++;suggestion="";}
    async void Suggest(){
        if(testDir!=null||sources.Count!=1||templates.Count>1)return;
        int ticket=generation;
        await Task.Delay(260);
        if(ticket==generation&&!busy&&page==0&&view=="")await SuggestCore();
    }
    async Task SuggestCore(){
        int ticket=generation;
        if(sources.Count!=1||templates.Count>1)return;
        var job=Request("journal",sources[0],templates.FirstOrDefault());
        job["journal"]="";job["guide"]="";
        if(journalHint!=null)journalHint.Text="正在本机识别期刊…";
        string hint="未确认目标期刊，可填写刊名或 ISSN";
        try{
            Dict info=await Task.Run(()=>Run(job,false));
            if(Get(info,"ok")=="True"){
                string name=Get(info,"journal");
                var plan=(Dict)info["submission"];
                if(name!="")hint=name+"    ·    "+Get(plan,"origin");
                else if(Arr(info,"choices").Length>0)hint="发现候选期刊，请点右侧核对";
            }
        }catch{}
        if(ticket!=generation)return;
        suggestion=hint;
        if(journalHint!=null){journalHint.Text=hint;journalHint.ToolTip=hint;}
    }
    void JournalRow(StackPanel parent){
        var row=Add(parent,Columns(0,-1,0),Pad(13,4,5,0));
        Cell(row,Txt("目标期刊",14,fg,true),0,Pad(0,0,18));
        var box=new Grid();
        var label=journalHint=Add(box,Txt(suggestion==""?BlankHint:suggestion,13,dim));label.ToolTip=label.Text;
        label.IsHitTestVisible=false;label.VerticalAlignment=VerticalAlignment.Center;
        label.TextWrapping=TextWrapping.NoWrap;label.TextTrimming=TextTrimming.CharacterEllipsis;
        var input=Add(box,new TextBox{Text=journal,FontSize=14,MaxLength=145,Foreground=Ink(fg),Background=Brushes.Transparent,BorderThickness=new Thickness(0),CaretBrush=Ink(fg),VerticalContentAlignment=VerticalAlignment.Center,Padding=new Thickness(0),MinHeight=34});
        label.Visibility=journal==""?Visibility.Visible:Visibility.Hidden;
        input.GotFocus+=(s,e)=>{label.Visibility=Visibility.Hidden;};
        input.LostFocus+=(s,e)=>{label.Visibility=journal==""?Visibility.Visible:Visibility.Hidden;};
        input.TextChanged+=(s,e)=>{journal=input.Text;label.Visibility=journal==""&&!input.IsFocused?Visibility.Visible:Visibility.Hidden;};
        input.KeyDown+=(s,e)=>{if(e.Key==Key.Enter){e.Handled=true;Start("journal");}};
        Cell(row,Box(box,bg,9,null,Pad(12,2,10,2)),1);
        Cell(row,Btn("核对投稿要求",()=>Start("journal"),"view",false,false,green,13,11,9),2,Pad(5));
        if(guide!=""){
            var guideRow=Add(parent,Columns(-1,0),Pad(12,8,8));
            var n=Cell(guideRow,Txt("已导入指南   "+Path.GetFileName(guide),12,dim),0);
            n.TextWrapping=TextWrapping.NoWrap;n.TextTrimming=TextTrimming.CharacterEllipsis;
            Cell(guideRow,Btn("移除",()=>{guide="";Draw();},null,false,false,dim,12,5,4),1);
        }
    }
    void PickGuide(){
        var d=new Microsoft.Win32.OpenFileDialog{Title="期刊官网投稿指南  ·  选择本地文件",Filter="投稿指南|*.txt;*.htm;*.html;*.pdf",CheckFileExists=true,DereferenceLinks=false,AddExtension=false};
        if(d.ShowDialog(this)==true){
            guide=d.FileName;view="";Draw();
            if(sources.Any())Start("journal");
        }
    }
    string ColLabel(string k){return k=="1"?"单栏":k=="2"?"双栏":k==""?"未提供":"待核实";}
    void JournalReport(StackPanel s,Panel bar){
        var plan=(Dict)selected["submission"];
        bool official=Get(selected,"official")!="";
        if(sources.Count==1&&templates.Count<=1&&page==0)
            Add(bar,Btn("生成单栏稿",()=>Start("format"),"arrow",true),Pad(0,0,9,6));
        if(official){
            Add(bar,Btn("查看官网",OpenGuide,"template",false,true),Pad(0,0,9,6));
            Add(bar,Btn("联网核对指南",FetchGuide,"check",false,true),Pad(0,0,9,6));
        }else Add(bar,Btn("查找期刊官网",SearchGuide,"view",false,true),Pad(0,0,9,6));
        Add(bar,Btn("导入官网指南",PickGuide,"add",false,true),Pad(0,0,0,6));
        ColumnSummary(s,plan);
        JournalNotes(s,official);
    }
    void ColumnSummary(StackPanel s,Dict plan){
        var row=Columns(-1,1,-1,1,-1);
        string[] titles={"作者原稿","样刊 PDF","投稿副本"};
        string[] values={ColLabel(Get(plan,"source_columns")),ColLabel(Get(plan,"sample_columns")),"单栏 Word"};
        for(int i=0;i<3;i++){
            var col=Cell(row,Stack(),i*2,Pad(21,3,5,4));
            Add(col,Txt(titles[i],12,dim));
            Add(col,Txt(values[i],19,i==2?green:fg,true),Pad(0,6));
            if(i<2)Cell(row,new Border{Width=1,Background=Ink(edge)},2*i+1);
        }
        Add(s,Box(row,panel,14,edge,Pad(0,14,0,14)),Pad(0,2,0,16));
    }
    void JournalNotes(StackPanel s,bool official){
        var guesses=Arr(selected,"choices");
        if(!official){
            Add(s,Txt("未匹配内置官网时，可用手填刊名查找官网，再导入作者指南。",12,dim),Pad(0,2,0,8));
        }
        if(guesses.Length>0&&!official){
            Add(s,Txt("其他候选    点击确认后重新识别",12,dim),Pad(0,5,0,6));
            foreach(object item in guesses){
                string name=Convert.ToString(item);
                var b=Add(s,Btn(name,()=>{journal=name;Start("journal");},"add",false,true),Pad(0,0,6,5));
                b.HorizontalAlignment=HorizontalAlignment.Left;
            }
        }
        Heading(s,"投稿要求与来源");
        var lines=Arr(selected,"lines").Skip(1).Select(x=>Convert.ToString(x)).ToArray();
        foreach(string l in lines){
            if(l.StartsWith("#")){Hr(s,14,0);Heading(s,l.Substring(1));continue;}
            if(l==Get(selected,"official")||l.StartsWith("待核实候选")||l.StartsWith("作者稿建议")||l.StartsWith("样刊双栏")||l.StartsWith("正文在相同")||l.StartsWith("样刊 PDF")||l.StartsWith("刊名线索")||l.StartsWith("样刊仅供"))continue;
            var t=Add(s,Txt(l,13.4,fg),Pad(0,3,0,5));t.LineHeight=22;
        }
    }
    bool ConfirmPublic(string description){
        return testDir==null && MessageBox.Show(this,description+"\n\n不发送论文、样刊、文件名或本地路径。访问网站会暴露 IP 等常规网络信息。仅允许此次操作？","S1  ·  公开期刊资料",MessageBoxButton.YesNo,MessageBoxImage.Information,MessageBoxResult.No)==MessageBoxResult.Yes;
    }
    void Browse(string url){
        try{Process.Start(new ProcessStartInfo(url){UseShellExecute=true});}
        catch{Notice("无法打开默认浏览器，请在本机检查浏览器设置。");}
    }
    bool OfficialUrl(string url){
        Uri uri;
        return Uri.TryCreate(url,UriKind.Absolute,out uri)&&uri.Scheme=="https"&&uri.IsDefaultPort&&uri.UserInfo==""&&
            new[]{"journals.plos.org","www.sciencedirect.com","www.cambridge.org","www.nature.com","pubs.aip.org"}.Contains(uri.Host);
    }
    void OpenGuide(){
        string url=Get(selected,"official");
        if(OfficialUrl(url)&&ConfirmPublic("在默认浏览器中打开期刊官网。浏览器可能保存访问记录。\n\n"+url))Browse(url);
    }
    void SearchGuide(){
        string name=journal.Trim();
        if(name==""||name.Length>145||name.IndexOfAny(new[]{'/','\\','@',':','?','#'})>=0){
            Notice("为避免把文件中的线索发往搜索引擎，请先返回工作台，手动填入希望公开查询的期刊名，再点“核对投稿要求”。");return;
        }
        string q=name+" journal official guide for authors 投稿指南";
        if(ConfirmPublic("将以下公开检索词发送给必应。请确认其中只有公开刊名。浏览器可能保留记录。\n\n"+q))
            Browse("https://www.bing.com/search?q="+Uri.EscapeDataString(q));
    }
    Dict PublicRequest(int index){
        var info=new ProcessStartInfo(Python(),"-I -B -X utf8 tools/FetchGuide.py"){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)};
        info.EnvironmentVariables.Clear();
        foreach(string k in new[]{"SystemRoot","WINDIR","TEMP","TMP"})info.EnvironmentVariables[k]=Environment.GetEnvironmentVariable(k)??"";
        using(var p=Process.Start(info)){
            p.BeginErrorReadLine();
            var bytes=Encoding.ASCII.GetBytes("S1 "+index.ToString(CultureInfo.InvariantCulture)+"\n");
            p.StandardInput.BaseStream.Write(bytes,0,bytes.Length);p.StandardInput.Close();
            var read=p.StandardOutput.ReadToEndAsync();
            if(!p.WaitForExit(24000)){p.Kill();throw new TimeoutException();}
            var result=read.Result;
            if(result.Length>250000)throw new InvalidDataException();
            return Json().Deserialize<Dict>(result);
        }
    }
    async void FetchGuide(){
        string url=Get(selected,"official");int index;
        if(busy||!OfficialUrl(url)||!Int32.TryParse(Get(selected,"catalog_id"),out index)||index<0)return;
        if(!ConfirmPublic("仅请求这一个内置的公开投稿指南。网络进程只收到期刊编号。成功后可保存公开摘录并核对格式。\n\n"+url))return;
        busy=true;cancelled=false;currentName="";status="正在查询公开投稿要求";Draw();
        Dict response=null;
        try{response=await Task.Run(()=>PublicRequest(index));}
        catch{}finally{busy=false;gate.Set();Draw();}
        if(cancelled)return;
        if(response==null||Get(response,"ok")!="True"||Get(response,"text")==""){
            Notice("未取得官网正文，原有方案保留。\n"+Get(response,"summary")+"\n\n可使用“查看官网”，将作者指南保存为 TXT、HTML 或 PDF，再点“导入官网指南”。");return;
        }
        string text=Get(response,"text");
        if(MessageBox.Show(this,"以下为官网公开摘录预览。仅解析可确定的投稿要求，保留原稿。是否另存完整摘录并导入核对？\n\n"+text.Substring(0,Math.Min(620,text.Length)),"官网投稿指南",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        var save=new Microsoft.Win32.SaveFileDialog{Title="另存为新的本地指南文件",FileName="投稿指南-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".txt",Filter="纯文本|*.txt",DefaultExt=".txt",OverwritePrompt=true};
        if(save.ShowDialog(this)!=true)return;
        try{
            if(save.FileName.StartsWith(@"\\")||!save.FileName.EndsWith(".txt",StringComparison.OrdinalIgnoreCase))throw new IOException();
            using(var f=new FileStream(save.FileName,FileMode.CreateNew,FileAccess.Write))
            using(var w=new StreamWriter(f,new UTF8Encoding(false))){w.WriteLine(url);w.WriteLine(text);}
            guide=save.FileName;view="";Draw();Start("journal");
        }catch{Notice("无法另存，请使用新的本地 TXT 文件名。");}
    }

}}
