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

    static string root=AppDomain.CurrentDomain.BaseDirectory;
    static string Rel(string name){return Path.Combine(root,name);}
    static string Get(Dict obj,string key){return obj!=null && obj.ContainsKey(key) ? Convert.ToString(obj[key],CultureInfo.InvariantCulture) : "";}
    static JavaScriptSerializer Json(){return new JavaScriptSerializer {MaxJsonLength=33554432,RecursionLimit=60};}
    static Brush Ink(string hex){ return new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex)); }
    static Thickness Pad(double a,double b=0,double c=0,double d=0){return new Thickness(a,b,c,d);}
    static FontFamily Font(string name){ return new FontFamily(name); }
    string bg,panel,fg,dim,subtle,edge,hover,sel,rust,tag,blue,green,tint,olive;
    int theme=0; double scale=1;
    bool small=false;
    void Palette(){
        bool night=theme==2 || (theme==3 && DarkSystem());
        bg=night?"#1D2625":theme==1?"#FFFFFF":"#FAF9F5";
        panel=night?"#273331":"#FFFFFF";fg=night?"#F3F2EC":"#273533";
        dim=night?"#B9B6B0":"#646D69";subtle=night?"#18201F":theme==1?"#F5F5F6":"#EEF0E9";
        edge=night?"#404B48":"#DFE3DC";hover=night?"#34413F":"#E4E9E3";
        sel=night?"#354945":"#DCE6DF";rust=night?"#62B9A5":"#276C60";tag=night?"#23433D":"#E4F1EB";
        blue=night?"#A2BEDA":"#39766D";green=night?"#9BBBB1":"#426E60";tint=night?"#273447":"#E6F1EC";olive=night?"#243B32":"#E8F1EC";
    }
    static bool DarkSystem(){
        return Convert.ToInt32(Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize","AppsUseLightTheme",1))==0;
    }
    TextBlock Txt(string s,double size=14,string col=null,bool strong=false,string family="Microsoft YaHei UI"){
        return new TextBlock{Text=s,FontFamily=Font(family),FontSize=size,Foreground=Ink(col??fg),FontWeight=strong?FontWeights.SemiBold:FontWeights.Normal,VerticalAlignment=VerticalAlignment.Center,TextWrapping=TextWrapping.Wrap,LineStackingStrategy=LineStackingStrategy.MaxHeight};
    }
    StackPanel Stack(bool h=false){return new StackPanel{Orientation=h?Orientation.Horizontal:Orientation.Vertical};}
    static T Add<T>(Panel p,T el,Thickness? margin=null)where T:FrameworkElement{if(margin.HasValue)el.Margin=margin.Value;p.Children.Add(el);return el;}
    Grid Columns(params double[] cols){
        var p=new Grid();foreach(var c in cols)p.ColumnDefinitions.Add(new ColumnDefinition{Width=c==0?GridLength.Auto:c<0?new GridLength(-c,GridUnitType.Star):new GridLength(c)});
        return p;
    }
    T Cell<T>(Grid g,T el,int i,Thickness? margin=null)where T:FrameworkElement{Grid.SetColumn(el,i);return Add(g,el,margin);}
    Border Box(UIElement child,string fill=null,double radius=10,string border=null,Thickness? padding=null){
        return new Border{Child=child,Background=Ink(fill??panel),CornerRadius=new CornerRadius(radius),BorderThickness=new Thickness(border!=null?1:0),BorderBrush=Ink(border??"Transparent"),Padding=padding??new Thickness(0)};
    }
    void Hr(Panel p,double a=8,double b=8){Add(p,new Border{Height=1,Background=Ink(edge)},Pad(0,a,0,b));}
    static readonly Dictionary<string,string> paths=new Dictionary<string,string>{
        {"file","M5,3 L14,3 19,8 19,21 5,21 Z M13,3 V9 H19 M8,13 H16 M8,17 H13"},
        {"template","M4,3 H20 V21 H4 Z M4,9 H20 M10,9 V21 M14,13 H17 M14,17 H17"},
        {"add","M12,4 V20 M4,12 H20"},
        {"circle","M22,12 A10,10 0 1 0 2,12 A10,10 0 1 0 22,12 M12,7 V17 M7,12 H17"},
        {"paper","M4,5 Q8,3 12,6 Q16,3 20,5 V20 Q16,18 12,21 Q8,18 4,20 Z M12,6 V21"},
        {"photo","M3,4 H21 V20 H3 Z M3,17 L9,11 15,17 18,14 21,17 M17,8 A1.35,1.35 0 1 0 14.3,8 A1.35,1.35 0 1 0 17,8"},
        {"ref","M3,5 H10 V12 Q10,18 5,19 M3,5 V12 H10 M14,5 H21 V12 Q21,18 16,19 M14,5 V12 H21"},
        {"check","M15,3 H5 V21 H19 V14 M8,10 L11,13 21,3 M8,17 H15"},
        {"history","M3,11 A9,9 0 1 1 5,18 M3,5 V11 H8 M12,7 V12 L16,14"},
        {"swap","M3,8 H20 L16,4 M21,16 H4 L8,20"},
        {"lock","M7,10 V7 A5,5 0 0 1 17,7 V10 M5,10 H19 V21 H5 Z M12,14 V17"},
        {"options","M3,7 H7 M12,7 H21 M9.5,4.5 A2.5,2.5 0 1 0 9.5,9.5 A2.5,2.5 0 1 0 9.5,4.5 M3,17 H12 M17,17 H21 M14.5,14.5 A2.5,2.5 0 1 0 14.5,19.5 A2.5,2.5 0 1 0 14.5,14.5"},
        {"down","M5,9 L12,16 19,9"},{"arrow","M4,12 H20 M13,5 L20,12 13,19"},
        {"up","M5,14 L12,7 19,14 M12,7 V21"},{"x","M5,5 L19,19 M5,19 L19,5"},
        {"fold","M3,4 H21 V20 H3 Z M9,4 V20"},
        {"box","M4,6 H20 V20 H4 Z M2,3 H22 V6 H2 Z M9,10 H15"},
        {"folder","M2,5 H10 L13,8 H22 V20 H2 Z M2,10 H22"},
        {"back","M20,12 H4 M11,5 L4,12 11,19"},
        {"tick","M4,12 L10,18 20,6"},
        {"settings","M12,3 A9,9 0 1 1 11.99,3 M12,9 A3,3 0 1 1 11.99,9 M12,1 V4 M12,20 V23 M1,12 H4 M20,12 H23 M4.2,4.2 L6.2,6.2 M17.8,17.8 L19.8,19.8 M4.2,19.8 L6.2,17.8 M17.8,6.2 L19.8,4.2"},
        {"shield","M12,2 Q16,5 21,5 V11 Q21,18 12,22 Q3,18 3,11 V5 Q8,5 12,2 Z M8,12 L11,15 16,9"},
        {"sample","M6,3 H18 V21 L12,17 6,21 Z M10,9 H14 M12,7 V11"},
        {"copy","M8,8 H20 V21 H8 Z M4,16 V4 H16"},
        {"edit","M4,20 L5,15 17,3 21,7 9,19 Z M14,6 L18,10 M13,20 H21"},
        {"download","M12,3 V15 M6,9 L12,15 18,9 M3,16 V21 H21 V16"},
        {"view","M2,12 Q12,-2 22,12 Q12,26 2,12 Z M15,12 A3,3 0 1 0 9,12 A3,3 0 1 0 15,12"}
    };
    new UIElement Icon(string name,double size=18,string color=null){
        var c=new Canvas{Width=24,Height=24};
        if(name=="mark"){
            bool dark=bg=="#1D2625";
            Action<string,string> shape=(d,col)=>c.Children.Add(new System.Windows.Shapes.Path{Data=Geometry.Parse(d),Fill=Ink(col)});
            shape("M1,5 Q1,3 3,3 L13,1 Q15,0.8 15,3 L16,18 Q16,19 14,20 L5,22 Q3,22.4 3,20 Z",dark?"#57867C":"#A9C8B9");
            shape("M4,3.9 Q4,2 6,2 L17,2 Q19,2 19,4 L19,19 Q19,21 17,21 L6,21 Q4,21 4,19 Z",dark?"#BCD9CF":"#477C70");
            shape("M7.3,3.5 Q7.4,1.9 9.5,2.2 L20.6,4.1 Q22.65,4.4 22.3,6.4 L20.1,21 Q19.8,23.1 17.7,22.8 L6.9,20.9 Q4.9,20.6 5.2,18.7 Z",dark?"#458C80":"#235E54");
            shape("M14.6,3.0 L18.3,3.6 17,11.1 15.4,9.4 13.4,10.4 Z",dark?"#F2B489":"#DF8D62");
            shape("M8.5,14 L17.3,15.5 17.1,16.5 8.3,15 Z M8.1,16.7 L14,17.7 13.8,18.7 7.9,17.7 Z","#FAF5E8");
        } else {
            var f=new System.Windows.Shapes.Path{Data=Geometry.Parse(paths[name]),Stroke=Ink(color??fg),StrokeThickness=1.65,StrokeLineJoin=PenLineJoin.Round,StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round};
            c.Children.Add(f);
        }
        return new Viewbox{Width=size,Height=size,Child=c,VerticalAlignment=VerticalAlignment.Center};
    }
    Button Tap(UIElement child, Action fn,string fill="Transparent",string over=null,double rad=8,Thickness? pad=null,string rim=null){
        var border=Box(child,fill,rad,rim,pad);
        var elem=new FrameworkElementFactory(typeof(ContentPresenter));
        elem.SetBinding(ContentPresenter.ContentProperty,new System.Windows.Data.Binding("Content"){RelativeSource=System.Windows.Data.RelativeSource.TemplatedParent});
        var t=new ControlTemplate(typeof(Button)){VisualTree=elem};
        var b=new Button{Template=t,Content=border,Cursor=Cursors.Hand,HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch};
        b.MouseEnter+=(s,e)=>border.Background=Ink(over??hover);
        b.MouseLeave+=(s,e)=>border.Background=Ink(fill);
        b.Click+=(s,e)=>{try{fn();}catch(Exception err){Notice(err.Message);}};
        return b;
    }
    Button Btn(string label,Action fn,string icon=null,bool accent=false,bool outline=false,string color=null,double fs=13,double px=13,double py=9){
        var row=Stack(true);row.HorizontalAlignment=HorizontalAlignment.Center;
        string fc=accent?"#FFFFFF":color??fg;
        if(icon!=null)Add(row,(FrameworkElement)Icon(icon,fs+3,fc),Pad(0,0,label==""?0:7));
        if(label!="")Add(row,Txt(label,fs,fc,accent));
        return Tap(row,fn,accent?(bg=="#1D2625"?"#357D70":rust):outline?panel:"Transparent",accent?"#1B574D":hover,9,Pad(px,py,px,py),outline?edge:null);
    }
    void Notice(string msg){if(testDir!=null)throw new Exception(msg);MessageBox.Show(this,msg,"PaperGuard",MessageBoxButton.OK,MessageBoxImage.Information);}
    string[] titles={"论文排版","论文检查","参考文献","科研图片","版本对比","模板库","任务记录","设置","隐私与原文保护","恢复任务"};
    string[] symbols={"paper","check","ref","photo","swap","template","history","settings","shield","box"};
    void Nav(StackPanel sidebar,int n){
        var row=Stack(true);
        Add(row,(FrameworkElement)Icon(symbols[n],18,page==n?fg:dim),Pad(0,0,12));
        Add(row,Txt(titles[n],14,fg,page==n));
        Add(sidebar,Tap(row,()=>Go(n),page==n?sel:"Transparent",hover,8,Pad(13,10,9,10)),Pad(0,1,0,1));
    }
    void Root(){
        Palette();Background=Ink(bg);Foreground=Ink(fg);
        var frame=Columns(small?0:225,-1); frame.LayoutTransform=new ScaleTransform(scale,scale);
        Content=frame;
        if(!small){
            var side=new DockPanel{Background=Ink(subtle)};
            Cell(frame,side,0);side.Width=225;
            var low=Stack();low.Margin=Pad(14,0,14,14);DockPanel.SetDock(low,Dock.Bottom);side.Children.Add(low);
            Nav(low,7);Hr(low,10,13);
            var pr=Stack(true);var ava=Box(Txt("P",17,"#FFFDF7",false,"Georgia"),"#A5684E",20,null,Pad(12,5,10,6));ava.Width=36;ava.Height=36;Add(pr,ava,Pad(0,0,10));
            var labels=Add(pr,Stack());Add(labels,Txt("个人工作区",13,fg,true));Add(labels,Txt("本机使用",11.5,dim),Pad(0,3));
            Add(low,Tap(pr,()=>Go(8),"Transparent",hover,8,Pad(9,4,9,4)));
            var s=Stack();s.Margin=Pad(14,0,14,0);
            side.Children.Add(new ScrollViewer{Content=s,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
            var brand=Add(s,Stack(true),Pad(10,24,0,27));
            Add(brand,(FrameworkElement)Icon("mark",31,rust),Pad(0,0,10));
            Add(brand,Txt("PaperGuard",21,fg,true,"Georgia"));
            var newrow=Stack(true);
            Add(newrow,(FrameworkElement)Icon("circle",19,rust),Pad(0,0,11));
            Add(newrow,Txt("新建任务",14,fg,true));
            Add(s,Tap(newrow,Reset,panel,hover,10,Pad(13,11,13,11),edge),Pad(0,0,0,23));
            Add(s,Txt("工作台",11.5,dim),Pad(13,0,0,7));
            for(int i=0;i<5;i++)Nav(s,i);
            Add(s,Txt("管理",11.5,dim),Pad(13,23,0,7));Nav(s,5);Nav(s,6);Nav(s,9);
        }
        var host=Cell(frame,new DockPanel(),1);
        var header=Columns(0,-1,0);header.Margin=Pad(21,15,23,10);DockPanel.SetDock(header,Dock.Top);host.Children.Add(header);
        var fold=Cell(header,Btn("",()=>{small=!small;Draw();},"fold",false,false,dim,15,8,7),0);fold.ToolTip="收起或展开侧栏";
        Cell(header,Txt(titles[page],14,dim,true),1,Pad(10,0));
        var badge=Stack(true);
        Add(badge,(FrameworkElement)Icon("shield",17,green),Pad(0,0,6));Add(badge,Txt("本地模式",12.8,green));
        var privacy=Cell(header,Tap(badge,()=>Go(8),"Transparent",hover,9,Pad(10,7,10,7)),2);privacy.ToolTip="查看 S0 保护范围";
        var foot=Txt("PaperGuard 仅在副本上排版。请核对结果后再提交。",11.7,dim);
        foot.HorizontalAlignment=HorizontalAlignment.Center;foot.Margin=Pad(0,11,0,17);DockPanel.SetDock(foot,Dock.Bottom);host.Children.Add(foot);
        area=new Grid{Margin=Pad(27,0,27,0)};host.Children.Add(area);
    }

}}
