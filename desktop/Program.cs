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

    static string[] skillnames={"paper-guard","paper-template","paper-format","paper-reference","paper-ref-check","paper-figure","paper-table","paper-equation","paper-language","paper-data-check","paper-statistics","paper-logic","paper-review","paper-integrity","paper-blind","paper-compare","paper-submission","paper-privacy","paper-recovery"};
    void Skill(string key){
        int i=Array.IndexOf(skillnames,key);
        if(i<0)throw new Exception("未知技能");
        page=new[]{0,5,0,2,1,3,1,1,1,1,1,1,1,1,1,4,1,8,9}[i];
        string[] rules={"","","","","references","","table","equation","language","data","statistics","logic","review","integrity","blind","","submission","",""};
        if(rules[i]!=""){checks=new HashSet<string>{rules[i]};pack="自定义";}
    }
    Desk(string test,string name){
        testDir=test;Title="PaperGuard   —   个人论文排版助手  1.2.0";
        Width=Math.Min(1190,SystemParameters.WorkArea.Width);Height=Math.Min(804,SystemParameters.WorkArea.Height);MinWidth=Math.Min(930,SystemParameters.WorkArea.Width);MinHeight=Math.Min(688,SystemParameters.WorkArea.Height);
        WindowStartupLocation=WindowStartupLocation.CenterScreen;
        UseLayoutRounding=true;SnapsToDevicePixels=true;
        TextOptions.SetTextFormattingMode(this,TextFormattingMode.Display);
        FontFamily=Font("Microsoft YaHei UI");
        Preset(1);LoadPrefs();Skill(name);Draw();
        PreviewKeyDown+=(s,e)=>{if(e.Key==Key.Escape&&!busy&&view!=""){view="";Draw();}};
        Closing+=(s,e)=>{if(busy){cancelled=true;gate.Set();e.Cancel=true;}};
    }
    CheckBox FindCheck(DependencyObject p){
        for(int i=0;i<VisualTreeHelper.GetChildrenCount(p);i++){
            var it=VisualTreeHelper.GetChild(p,i);
            if(it is CheckBox)return (CheckBox)it;
            var c=FindCheck(it);if(c!=null)return c;
        }
        return null;
    }
    Button Find(DependencyObject root,string name){
        for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){
            var it=VisualTreeHelper.GetChild(root,i);
            if(it is Button && ((Button)it).Name==name)return (Button)it;
            var other=Find(it,name);if(other!=null)return other;
        }return null;
    }
    void Capture(string name){
        var main=(FrameworkElement)Content;
        main.Measure(new Size(1160,766));main.Arrange(new Rect(0,0,1160,766));main.UpdateLayout();
        var png=new PngBitmapEncoder();var bmp=new RenderTargetBitmap(1160,766,96,96,PixelFormats.Pbgra32);
        var vis=new DrawingVisual();
        using(var ctx=vis.RenderOpen()){
            ctx.DrawRectangle(Ink(bg),null,new Rect(0,0,1160,766));
            ctx.DrawRectangle(new VisualBrush(main){Stretch=Stretch.None,AlignmentX=AlignmentX.Left,AlignmentY=AlignmentY.Top},null,new Rect(0,0,1160,766));
        }
        bmp.Render(vis);png.Frames.Add(BitmapFrame.Create(bmp));
        using(var f=File.Open(Path.Combine(testDir,name+".png"),FileMode.CreateNew))png.Save(f);
    }
    void WriteIcon(){
        var icons=new List<byte[]>();int[] widths={16,24,32,48,64,128,256};
        foreach(int a in widths){
            var el=Icon("mark",a,rust);
            el.Measure(new Size(a,a));el.Arrange(new Rect(0,0,a,a));el.UpdateLayout();
            var bmp=new RenderTargetBitmap(a,a,96,96,PixelFormats.Pbgra32);bmp.Render(el);
            var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
            using(var ms=new MemoryStream()){enc.Save(ms);icons.Add(ms.ToArray());}
        }
        using(var f=new BinaryWriter(File.Open(Path.Combine(testDir,"PaperGuard.ico"),FileMode.CreateNew))){
            f.Write((short)0);f.Write((short)1);f.Write((short)icons.Count);
            int off=6+16*icons.Count;
            for(int i=0;i<icons.Count;i++){
                f.Write((byte)(widths[i]%256));f.Write((byte)(widths[i]%256));f.Write((short)0);
                f.Write((short)1);f.Write((short)32);f.Write(icons[i].Length);f.Write(off);off+=icons[i].Length;
            }
            foreach(var buf in icons)f.Write(buf);
        }
    }
    async void Smoke(){
        try{
            outDir=testDir;WriteIcon();Capture("home");Example();await SuggestCore();Capture("filled");
            if(!suggestion.Contains("PLOS ONE"))throw new Exception("journal suggestion");
            Start("journal");while(busy)await Task.Delay(45);
            if(Get(selected,"journal")!="PLOS ONE"||Get(selected,"official")!="https://journals.plos.org/plosone/s/submission-guidelines")throw new Exception("journal preview");
            Capture("journal");view="";Draw();
            view="options";Draw();Capture("options");view="";Draw();Capture("ready");
            var button=Find((DependencyObject)Content,"SubmitButton");
            if(button==null)throw new Exception("SubmitButton");
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));while(busy)await Task.Delay(60);
            if(selected==null||Get(selected,"ok")!="True")throw new Exception(Get(selected,"summary"));
            Capture("result");
            Pair(sources[0],Get(selected,"result"));while(busy)await Task.Delay(60);
            Capture("compare");
            Go(0);templates.Clear();Start("format");while(busy)await Task.Delay(45);
            if(Get(selected,"journal")!="PLOS ONE"||Get(selected,"ok")!="True")throw new Exception("no template");
            journal="ATE";Start("journal");while(busy)await Task.Delay(45);
            if(Get(selected,"journal")!="Applied Thermal Engineering")throw new Exception("journal override");
            journal="";Go(0);sources.Clear();templates.Clear();ForgetSuggestion();
            SelectFiles(false,new[]{Rel("examples/合成论文.docx")});
            Start("journal");while(busy)await Task.Delay(45);
            if(Get(selected,"ok")!="True"||Get(selected,"official")!="")throw new Exception("unknown journal");
            Capture("unknown");
            for(int p=1;p<=9;p++){Go(p);Capture("p"+p);}
            theme=2;Reset();Capture("night");
            Go(5);Example();Start("profile");while(busy)await Task.Delay(45);
            if(Get(selected,"ok")!="True")throw new Exception("profile");Pin(Get(selected,"folder"));Capture("library");
            if(!Directory.GetFiles(LibraryRoot(),"*.json").Any())throw new Exception("library");
            foreach(string k in skillnames){Skill(k);Draw();}
            Go(1);Example();view="options";Draw();Capture("toggle");
            var option=FindCheck((DependencyObject)Content);
            if(option==null)throw new Exception("no checkbox");
            bool previous=option.IsChecked==true;option.IsChecked=!previous;option.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(checks.Contains("headings")==previous)throw new Exception("toggle did not change state");
            Go(0);Example();gate.Reset();gate.Set();Start("format");gate.Reset();await Task.Delay(550);
            if(!busy)throw new Exception("did not pause");
            cancelled=true;gate.Set();while(busy)await Task.Delay(35);
            if(selected==null||!Get(selected,"summary").Contains("取消"))throw new Exception("did not cancel");
            view="";Draw();Start("format");
            gate.Reset();await Task.Delay(180);gate.Set();while(busy)await Task.Delay(45);
            if(Get(selected,"ok")!="True")throw new Exception("resume");
            File.WriteAllText(Path.Combine(testDir,"desktop-test.txt"),"2-column PDF / manuscript only / override / 19 routes / 10 pages / native button / DOCX / compare / theme / toggle / pause / cancel / continue verified");
            Application.Current.Shutdown(0);
        }catch(Exception ex){File.WriteAllText(Path.Combine(testDir,"desktop-test.txt"),ex.ToString());Application.Current.Shutdown(1);}
    }
    [STAThread] public static int Main(string[] args){
        var app=new Application();app.ShutdownMode=ShutdownMode.OnExplicitShutdown;
        string test=null,skill="paper-guard";
        if(args.Length==2&&args[0]=="--render-test"){
            if(!Directory.Exists(args[1])||Directory.EnumerateFileSystemEntries(args[1]).Any())return 4;
            test=args[1];
        }
        else if(args.Length==2&&args[0]=="--skill")skill=args[1];else if(args.Length!=0)return 3;
        try{
            var w=new Desk(test,skill);
            if(test!=null){
                app.Dispatcher.BeginInvoke(new Action(w.Smoke));
                return app.Run();
            }
            app.ShutdownMode=ShutdownMode.OnMainWindowClose;
            return app.Run(w);
        }catch(Exception e){
            if(test!=null)File.WriteAllText(Path.Combine(test,"desktop-test.txt"),e.ToString());
            else MessageBox.Show("无法启动。请检查程序是否完整。\n"+e.Message,"PaperGuard");
            return 2;
        }
    }

}}
