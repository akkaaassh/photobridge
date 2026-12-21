package com.photobridge.gateway;

import android.app.*;
import android.os.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.provider.Settings;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.util.concurrent.*;

public class MainActivity extends Activity {
    Client client; Typeface regular,bold; LinearLayout root,body; TextView status,progressText; ProgressBar progress;
    final ExecutorService executor=Executors.newSingleThreadExecutor(); final Handler handler=new Handler();
    boolean dark,busy,online,active; int tab=0; String message=""; JSONArray queue=new JSONArray();
    int bg,card,fg,muted,accent,border; boolean pendingOne=true;
    final Runnable poll=new Runnable(){public void run(){if(active){if(client.paired()&&!busy)refresh(false);handler.postDelayed(this,15000);}}};
    @Override public void onCreate(Bundle b){super.onCreate(b);client=new Client(this);regular=Typeface.createFromAsset(getAssets(),"Inter-Regular.ttf");bold=Typeface.createFromAsset(getAssets(),"Inter-Bold.ttf");render();}
    @Override protected void onResume(){super.onResume();active=true;handler.removeCallbacks(poll);handler.post(poll);}
    @Override protected void onPause(){active=false;handler.removeCallbacks(poll);super.onPause();}
    @Override protected void onDestroy(){handler.removeCallbacks(poll);executor.shutdown();super.onDestroy();}
    int dp(float n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    int color(String s){return Color.parseColor(s);}
    GradientDrawable shape(int fill,int radius,int stroke){GradientDrawable d=new GradientDrawable();d.setColor(fill);d.setCornerRadius(dp(radius));if(stroke!=0)d.setStroke(dp(1),stroke);return d;}
    TextView label(String s,int size,int col,boolean strong){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(col);t.setTypeface(strong?bold:regular);t.setLineSpacing(dp(3),1);return t;}
    LinearLayout vertical(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
    void add(LinearLayout p,View v,int gap){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(gap);p.addView(v,lp);}
    TextView button(String s,boolean main,Runnable action){TextView v=label(s,14,main?(dark?color("#121D17"):Color.WHITE):fg,true);v.setGravity(Gravity.CENTER);v.setPadding(dp(14),dp(14),dp(14),dp(14));v.setBackground(shape(main?accent:card,17,main?0:border));v.setClickable(true);v.setFocusable(true);v.setOnClickListener(w->{if(!busy)action.run();else Toast.makeText(this,"Please wait for the current operation.",Toast.LENGTH_SHORT).show();});return v;}
    LinearLayout panel(){LinearLayout l=vertical();l.setPadding(dp(19),dp(19),dp(19),dp(19));l.setBackground(shape(card,23,border));return l;}
    void render(){if(isFinishing())return;
        String mode=client.prefs.getString("appearance","System");dark=mode.equals("Dark")||mode.equals("System")&&(getResources().getConfiguration().uiMode&48)==32;
        bg=color(dark?"#141716":"#F5F6F3");card=color(dark?"#202422":"#FFFFFF");fg=color(dark?"#EEF3EE":"#202721");muted=color(dark?"#A8B4AC":"#647267");accent=color(dark?"#A2CEAE":"#38694A");border=color(dark?"#343C36":"#DFE5DF");
        getWindow().setStatusBarColor(bg);getWindow().setNavigationBarColor(card);getWindow().getDecorView().setSystemUiVisibility(dark?0:View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|(Build.VERSION.SDK_INT>=26?View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR:0));
        root=vertical();root.setBackgroundColor(bg);setContentView(root);
        LinearLayout head=new LinearLayout(this);head.setGravity(Gravity.CENTER_VERTICAL);head.setPadding(dp(22),dp(18),dp(22),dp(10));
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.ic_launcher);head.addView(icon,new LinearLayout.LayoutParams(dp(42),dp(42)));
        LinearLayout titles=vertical();titles.setPadding(dp(12),0,0,0);titles.addView(label("PhotoBridge",21,fg,true));titles.addView(label("Pixel gateway",12,muted,false));head.addView(titles);root.addView(head);
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);scroll.setClipToPadding(false);body=vertical();body.setPadding(dp(22),dp(12),dp(22),dp(24));scroll.addView(body);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        status=label("",13,muted,true);progressText=label(message,13,muted,false);progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setMax(100);progress.setProgressTintList(android.content.res.ColorStateList.valueOf(accent));progress.setVisibility(busy?View.VISIBLE:View.GONE);
        if(tab==0){
            add(body,label("Your photo bridge",27,fg,true),0);
            LinearLayout p=panel();p.addView(status);add(p,label(client.paired()?client.server():"Connect to your Windows PC",15,fg,true),12);
            add(p,label(client.paired()?"Files travel directly over your home network.":"Open Devices on your PC and generate a pairing QR code.",14,muted,false),8);
            add(p,button(client.paired()?"Check connection":"Scan pairing QR",true,()->{if(client.paired())refresh(true);else scan();}),19);
            if(!client.paired())add(p,button("Paste pairing code",false,this::paste),8);add(body,p,18);
            LinearLayout t=panel();t.addView(label("Receive photos",19,fg,true));add(t,label("Start with one file to test the complete transfer.",14,muted,false),7);add(t,button("Receive one file",true,()->receive(true)),17);add(t,button("Receive batch · up to 5 GB",false,()->receive(false)),9);add(body,t,13);
        } else if(tab==1){
            add(body,label("Transfer queue",27,fg,true),0);add(body,status,10);add(body,button("Refresh queue",false,()->refresh(true)),15);
            if(queue.length()==0)add(body,label("No queued files. Add or scan photos on Windows.",14,muted,false),18);
            for(int i=0;i<Math.min(queue.length(),100);i++){JSONObject f=queue.optJSONObject(i);if(f==null)continue;LinearLayout p=panel();p.addView(label(f.optString("name"),14,fg,true));add(p,label(android.text.format.Formatter.formatFileSize(this,f.optLong("size")),12,muted,false),4);add(body,p,9);}
        } else if(tab==2){
            add(body,label("Google Photos",27,fg,true),0);LinearLayout p=panel();p.addView(label("Camera folder",18,fg,true));add(p,label("Verified files are saved to DCIM/Camera. PhotoBridge never changes capture metadata or deletes your photos.",14,muted,false),9);add(p,button("Open Google Photos",true,()->{Intent i=getPackageManager().getLaunchIntentForPackage("com.google.android.apps.photos");if(i!=null)startActivity(i);else say("Google Photos is not installed.");}),17);add(body,p,18);add(body,label("Delivered to Pixel does not mean backed up to Google Photos. Check backup status in Google Photos.",14,muted,false),15);
        } else {
            add(body,label("Settings",27,fg,true),0);LinearLayout p=panel();p.addView(label("Appearance",18,fg,true));add(p,button(mode,false,()->new AlertDialog.Builder(this).setTitle("Appearance").setItems(new String[]{"System","Light","Dark"},(d,i)->{client.prefs.edit().putString("appearance",new String[]{"System","Light","Dark"}[i]).apply();render();}).show()),12);add(body,p,16);
            p=panel();p.addView(label("Connection",18,fg,true));add(p,status,8);add(p,button("Pair another PC",false,this::scan),12);add(p,button("Paste pairing code",false,this::paste),8);if(client.paired())add(p,button("Forget this PC",false,()->new AlertDialog.Builder(this).setTitle("Forget PC?").setMessage("Photos already saved on this Pixel will remain. Revoke access on Windows too.").setPositiveButton("Forget",(d,i)->{client.forget();online=false;queue=new JSONArray();render();}).setNegativeButton("Cancel",null).show()),8);add(body,p,12);
            p=panel();p.addView(label("Software updates",18,fg,true));add(p,label("Version "+version(),13,muted,false),6);add(p,button("GitHub repository",false,this::repo),12);add(p,button("Check for updates",true,this::updates),8);add(body,p,12);
        }
        add(body,progressText,16);add(body,progress,6);
        LinearLayout nav=new LinearLayout(this);nav.setPadding(dp(8),dp(8),dp(8),dp(9));nav.setBackgroundColor(card);String[] titlesNav={"Home","Queue","Backup","Settings"};String[] symbols={"⌂","≡","▣","⚙"};
        for(int i=0;i<4;i++){final int index=i;TextView t=label(symbols[i]+"\n"+titlesNav[i],12,i==tab?accent:muted,i==tab);t.setGravity(Gravity.CENTER);t.setPadding(dp(3),dp(8),dp(3),dp(8));if(i==tab)t.setBackground(shape(dark?color("#303B32"):color("#E7F0E7"),16,0));LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.setMargins(dp(3),0,dp(3),0);nav.addView(t,lp);t.setOnClickListener(v->{tab=index;render();});}root.addView(nav);
        updateStatus();
    }
    void updateStatus(){if(status!=null){status.setText(!client.paired()?"○ Not paired":online?"● Connected to Windows":"○ Windows offline / checking");status.setTextColor(online?accent:muted);}}
    void say(String s){message=s;if(progressText!=null)progressText.setText(s);}
    interface Job{void run()throws Exception;}
    void runJob(String intro,Job job){if(busy)return;busy=true;say(intro);if(progress!=null){progress.setVisibility(View.VISIBLE);progress.setIndeterminate(true);}executor.execute(()->{try{job.run();}catch(Exception e){runOnUiThread(()->say(e.getMessage()==null?e.toString():e.getMessage()));}finally{runOnUiThread(()->{busy=false;render();});}});}
    void refresh(boolean visible){if(!client.paired()){if(visible)say("Pair your PC first.");return;}if(busy)return;busy=true;executor.execute(()->{try{Transfer t=new Transfer(this,client);client.heartbeat(t.free(),battery());JSONArray q=client.manifest();runOnUiThread(()->{online=true;queue=q;if(visible)say("Connected · "+q.length()+" files queued");});}catch(Exception e){runOnUiThread(()->{online=false;if(visible)say("Connection failed: "+e.getMessage());});}finally{runOnUiThread(()->{busy=false;if(tab==1||visible)render();else updateStatus();});}});}
    int battery(){BatteryManager b=(BatteryManager)getSystemService(BATTERY_SERVICE);return b.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);}
    void pair(String s){runJob("Connecting securely…",()->{client.pair(s);Transfer t=new Transfer(this,client);client.heartbeat(t.free(),battery());JSONArray q=client.manifest();runOnUiThread(()->{online=true;queue=q;tab=0;say("Paired successfully.");});});}
    void scan(){if(checkSelfPermission(android.Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{android.Manifest.permission.CAMERA},10);return;}startActivityForResult(new Intent(this,ScannerActivity.class),12);}
    void paste(){EditText field=new EditText(this);field.setHint("PB1|https://…");field.setSingleLine(false);new AlertDialog.Builder(this).setTitle("Paste pairing code").setView(field).setPositiveButton("Connect",(d,i)->pair(field.getText().toString())).setNegativeButton("Cancel",null).show();}
    @Override protected void onActivityResult(int req,int result,Intent i){super.onActivityResult(req,result,i);if(req==12&&result==RESULT_OK&&i!=null)pair(i.getStringExtra("code"));}
    @Override public void onRequestPermissionsResult(int req,String[] p,int[] results){super.onRequestPermissionsResult(req,p,results);if(results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED){if(req==10)scan();if(req==11)receive(pendingOne);}else say("Permission denied. You can paste the code or enable storage permission in Settings.");}
    void receive(boolean one){if(!client.paired()){say("Pair the PC first.");return;}if(Build.VERSION.SDK_INT<=28&&checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)!=PackageManager.PERMISSION_GRANTED){pendingOne=one;requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE},11);return;}runJob("Receiving files…",()->{Transfer t=new Transfer(this,client);client.heartbeat(t.free(),battery());int n=t.run(one,(s,p)->runOnUiThread(()->{say(s);progress.setIndeterminate(false);progress.setProgress(p);}));JSONArray q=client.manifest();runOnUiThread(()->{online=true;queue=q;say(n==0?"No files queued.":n+" file(s) verified and delivered to Pixel.");});});}
    String version(){try{return getPackageManager().getPackageInfo(getPackageName(),0).versionName;}catch(Exception e){return "unknown";}}
    void repo(){EditText e=new EditText(this);e.setSingleLine(true);e.setHint("owner/repository");e.setText(client.prefs.getString("repository",""));new AlertDialog.Builder(this).setTitle("Public GitHub repository").setView(e).setPositiveButton("Save",(d,i)->{String r=e.getText().toString().trim();if(r.isEmpty()||Updates.validRepo(r)){client.prefs.edit().putString("repository",r).apply();say("Repository saved.");}else say("Enter owner/repository.");}).setNegativeButton("Cancel",null).show();}
    void updates(){String repo=client.prefs.getString("repository","");if(!Updates.validRepo(repo)){say("Set the GitHub repository first.");return;}runJob("Checking GitHub…",()->{Updates.Release release=Updates.latest(this,repo);runOnUiThread(()->{if(release==null){say("No newer Android release found.");return;}new AlertDialog.Builder(this).setTitle("Update "+release.version).setMessage("Download and verify the APK, then open the Android installer?").setNegativeButton("Cancel",null).setPositiveButton("Download",(d,i)->downloadUpdate(release)).show();});});}
    void downloadUpdate(Updates.Release r){if(Build.VERSION.SDK_INT>=26&&!getPackageManager().canRequestPackageInstalls()){startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+getPackageName())));say("Allow installs from PhotoBridge, then check again.");return;}runJob("Downloading verified update…",()->{Updates.download(this,r);runOnUiThread(()->{Intent i=new Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse("content://com.photobridge.gateway.update/update.apk"),"application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);try{startActivity(i);}catch(Exception e){say("Installer unavailable: "+e.getMessage());}});});}
}
