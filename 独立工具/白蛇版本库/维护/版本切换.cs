using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using System.Drawing;
using System.Collections.Generic;
using System.Threading;
class Switcher {
 static string dir=AppDomain.CurrentDomain.BaseDirectory;
 static string root=Path.GetFullPath(Path.Combine(dir,@"..\.."));
 static string[] targets={Path.Combine(root,@"独立工具\白蛇推荐"),Path.Combine(root,@"dist\授权版\猫头鹰-蔚蓝助手-2.10.44\_internal\white")};
 static string[] keys={"白蛇推荐.exe",@"_internal\base_library.zip"};
 static string[][] rows;
 static string hash(string f){using(var s=File.OpenRead(f))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
 static string source(string[] r,int i){return Path.Combine(dir,r[0],Path.GetFileName(keys[i]));}
 static string current(string t){
  string a=hash(Path.Combine(t,keys[0])),b=hash(Path.Combine(t,keys[1]));
  var r=rows.FirstOrDefault(x=>x[2]==a && x[3]==b);
  if(r==null)throw new Exception("发现未归档的白蛇文件，已停止切换。\n"+t);
  return r[0];
 }
 static void verify(string[] r){for(int i=0;i<2;i++)if(hash(source(r,i))!=r[i+2])throw new Exception("白蛇存档校验失败 "+r[0]);}
 static void apply(string[] r){
  verify(r);
  var change=targets.Where(t=>current(t)!=r[0]).ToArray();
  if(change.Length==0)return;
  string tag="."+Guid.NewGuid().ToString("N");
  var staged=new List<string>();var done=new Stack<string>();
  try{
   foreach(var t in change)for(int i=0;i<2;i++){
    string f=Path.Combine(t,keys[i]);
    using(File.Open(f,FileMode.Open,FileAccess.ReadWrite,FileShare.None)){}
    File.Copy(source(r,i),f+tag);staged.Add(f);
    if(hash(f+tag)!=r[i+2])throw new Exception("复制校验失败");
   }
   foreach(string f in staged){File.Replace(f+tag,f,f+tag+".bak");done.Push(f);}
   foreach(string t in targets)if(current(t)!=r[0])throw new Exception("切换校验失败");
  }catch{
   while(done.Count>0){string f=done.Pop();File.Replace(f+tag+".bak",f,null);}
   throw;
  }finally{foreach(string f in staged)File.Delete(f+tag);}
  foreach(string f in staged)File.Delete(f+tag+".bak");
 }
 [STAThread] static int Main(string[] args){
  try{
   using(var m=new Mutex(true,"Local\\White107VersionSwitch",out created)){
    if(!created)throw new Exception("已有白蛇版本切换器在运行。");
    using(var sr=new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("versions")))
     rows=sr.ReadToEnd().Trim().Split('\n').Select(s=>s.Trim().Split('\t')).ToArray();
    if(args.Length>0){
     if(args[0]=="--check"){foreach(var r in rows)verify(r);foreach(string t in targets)current(t);}
     else if(args[0].StartsWith("--switch="))apply(rows.Single(r=>r[0]==args[0].Substring(9)));
     else return 2;
     return 0;
    }
    Application.EnableVisualStyles();
    var w=new Form{Text="白蛇推荐 · 版本切换",ClientSize=new Size(554,338),StartPosition=FormStartPosition.CenterScreen,Font=new Font("Microsoft YaHei UI",10),FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,AutoScaleMode=AutoScaleMode.Dpi};
    var status=new Label{Left=20,Top=18,Width=515,Height=30,ForeColor=Color.Teal};
    var list=new ListBox{Left=20,Top=55,Width=514,Height=150,IntegralHeight=false,ItemHeight=28,DrawMode=DrawMode.OwnerDrawFixed};
    list.DrawItem+=(s,e)=>{if(e.Index<0)return;e.DrawBackground();TextRenderer.DrawText(e.Graphics,list.Items[e.Index].ToString(),list.Font,e.Bounds,e.ForeColor,TextFormatFlags.VerticalCenter|TextFormatFlags.Left);};
    foreach(var r in rows)list.Items.Add("  "+r[0]+"     "+r[1]);
    Action refresh=()=>{string a=current(targets[0]),b=current(targets[1]);status.Text="当前白蛇版本     独立启动   "+a+"       助手联动   "+b;list.SelectedIndex=Array.FindIndex(rows,r=>r[0]==b);};
    refresh();
    var info=new Label{Left=20,Top=218,Width=520,Height=53,Text="切换前请退出白蛇推荐和助手，切换后按原方式启动。\n只更换白蛇组件，主助手版本和个人设置保持不变。"};
    var btn=new Button{Left=355,Top=280,Width=179,Height=40,Text="切换到所选白蛇版本"};
    btn.Click+=(s,e)=>{try{apply(rows[list.SelectedIndex]);refresh();MessageBox.Show(w,"白蛇推荐已切换到 "+rows[list.SelectedIndex][0]+"，下次启动生效。");}catch(Exception ex){MessageBox.Show(w,ex.Message,"切换未完成");}};
    w.Controls.AddRange(new Control[]{status,list,info,btn});Application.Run(w);
   }
   return 0;
  }catch(Exception ex){if(args.Length==0)MessageBox.Show(ex.Message,"白蛇推荐版本切换");return 1;}
 }
 static bool created;
}
