package com.photobridge.gateway;

import android.animation.*;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.TextUtils;
import android.view.*;
import android.view.animation.*;
import android.widget.*;
import org.json.*;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;

/** The three pages, the status panel and the photo view. Receiving itself is done by Transfer. */
public class MainActivity extends Activity {
    static final int PHOTOS=0,DEVICES=1,SETTINGS=2;
    static final String[] FILTERS={"All","Videos","Live","Edited","RAW"};
    static final int[] FILTER_ICONS={R.drawable.ic_all,R.drawable.ic_video,R.drawable.ic_live,R.drawable.ic_edited,R.drawable.ic_raw};
    /** Thrown out of a progress report to end a download. The part already received stays for next time. */
    static final class Stopped extends RuntimeException{Stopped(){super("Stopped");}}

    Client client;Media media;Ui ui;
    final ExecutorService executor=Executors.newSingleThreadExecutor();final Handler handler=new Handler(Looper.getMainLooper());
    int tab=PHOTOS,filter=0,shown=40;
    boolean active,online,checked,checking,receiving,forgetting,pendingOne=true,problem;volatile boolean stopping;
    int waiting,total,arrived,percent;long lastDone;String message="",drawn="";
    List<Media.Item> fresh=new ArrayList<>(),saved=new ArrayList<>();Media.Item current;
    final Map<String,Cell> cells=new HashMap<>();

    FrameLayout root,page,capsule;LinearLayout nav,panel,photoList,filterRow;View dim,underline;ScrollView scroll;
    TextView title,note,pcText,hereText,messageText,oneButton;FrameLayout mainSlot;Ui.Ring ring;Ui.Trail trail;ImageView chevron;String mainShown="";
    boolean open;ValueAnimator morph;Viewer viewer;

    final Runnable poll=new Runnable(){public void run(){if(active){refresh();handler.postDelayed(this,15000);}}};

    // --- Life of the screen -------------------------------------------------------------
    @Override public void onCreate(Bundle b){super.onCreate(b);client=new Client(this);media=new Media(this,client);build();}
    @Override protected void onResume(){super.onResume();active=true;handler.removeCallbacks(poll);handler.post(poll);loadSaved();}
    @Override protected void onPause(){active=false;handler.removeCallbacks(poll);super.onPause();}
    @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);stopping=true;executor.shutdown();media.pool.shutdown();super.onDestroy();}
    @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);if("System".equals(appearance())&&ui.dark!=night())build();}
    @Override public void onBackPressed(){if(viewer!=null)viewer.close();else if(open)toggle(false);else if(tab!=PHOTOS)choose(PHOTOS);else super.onBackPressed();}
    void ui(Runnable r){runOnUiThread(()->{if(!isFinishing()&&!isDestroyed())r.run();});}
    String appearance(){return client.prefs.getString("appearance","System");}

    boolean night(){return (getResources().getConfiguration().uiMode&Configuration.UI_MODE_NIGHT_MASK)==Configuration.UI_MODE_NIGHT_YES;}

    void build(){
        String mode=appearance();boolean dark=mode.equals("Dark")||mode.equals("System")&&night();
        ui=new Ui(this,dark);open=false;viewer=null;if(morph!=null)morph.cancel();
        Window w=getWindow();w.setBackgroundDrawable(new ColorDrawable(ui.bg));w.setStatusBarColor(ui.bg);w.setNavigationBarColor(ui.bg);
        w.getDecorView().setSystemUiVisibility(dark?0:View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|(Build.VERSION.SDK_INT>=26?View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR:0));
        root=new FrameLayout(this);root.setBackgroundColor(ui.bg);root.setFitsSystemWindows(true);root.setKeepScreenOn(receiving);setContentView(root);
        LinearLayout all=ui.column();root.addView(all,new FrameLayout.LayoutParams(-1,-1));
        page=new FrameLayout(this);all.addView(page,new LinearLayout.LayoutParams(-1,0,1));
        ui.addRule(all,0);nav=ui.row();all.addView(nav,new LinearLayout.LayoutParams(-1,ui.dp(72)));
        dim=new View(this);dim.setBackgroundColor(0xff000000);dim.setAlpha(0);dim.setVisibility(View.GONE);dim.setOnClickListener(v->toggle(false));dim.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);root.addView(dim,new FrameLayout.LayoutParams(-1,-1));
        buildCapsule();drawPage(0);
    }
    void choose(int to){if(to==tab)return;int from=tab;tab=to;forgetting=false;if(open)toggle(false);drawPage(to>from?1:-1);}
    void drawPage(int side){
        page.removeAllViews();cells.clear();drawn="";
        View v=tab==PHOTOS?photosPage():tab==DEVICES?devicesPage():settingsPage();page.addView(v,new FrameLayout.LayoutParams(-1,-1));
        capsule.setVisibility(tab==PHOTOS?View.VISIBLE:View.GONE);
        if(side!=0){v.setAlpha(0);v.setTranslationX(side*ui.dp(28));v.animate().alpha(1).translationX(0).setDuration(450).setInterpolator(new DecelerateInterpolator(2)).start();}
        drawNav();sync();
    }
    void drawNav(){
        nav.removeAllViews();String[] names={"Photos","Devices","Settings"};int[] icons={R.drawable.ic_photo,R.drawable.ic_devices,R.drawable.ic_settings};
        for(int i=0;i<3;i++){
            final int to=i;int color=i==tab?ui.red:ui.second;LinearLayout t=ui.column();t.setGravity(Gravity.CENTER);
            t.addView(ui.icon(icons[i],color),new LinearLayout.LayoutParams(ui.dp(24),ui.dp(24)));TextView l=ui.label(names[i],12,color,ui.semibold);l.setGravity(Gravity.CENTER);l.setPadding(0,ui.dp(5),0,0);t.addView(l);
            ui.press(t,()->choose(to));t.setSelected(i==tab);t.setContentDescription(names[i]);nav.addView(t,new LinearLayout.LayoutParams(0,-1,1));
        }
    }

    // --- Status bar and its panel -------------------------------------------------------
    void buildCapsule(){
        capsule=new FrameLayout(this);capsule.setBackground(ui.shape(ui.bg,31,ui.dark?0xff3A3633:0));capsule.setElevation(ui.dp(8));ui.clip(capsule,31);capsule.setClickable(true);
        FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,ui.dp(62));lp.setMargins(ui.dp(18),ui.dp(14),ui.dp(18),0);root.addView(capsule,lp);
        LinearLayout box=ui.column();capsule.addView(box,new FrameLayout.LayoutParams(-1,-2));
        LinearLayout head=ui.row();head.setPadding(ui.dp(12),0,ui.dp(16),0);box.addView(head,new LinearLayout.LayoutParams(-1,ui.dp(62)));
        ring=new Ui.Ring(ui);head.addView(ring,new LinearLayout.LayoutParams(ui.dp(38),ui.dp(38)));
        LinearLayout words=ui.column();words.setPadding(ui.dp(13),0,ui.dp(8),0);head.addView(words,new LinearLayout.LayoutParams(0,-2,1));
        title=ui.label("",16,ui.text,ui.bold);note=ui.label("",13.5f,ui.second,ui.regular);for(TextView t:new TextView[]{title,note}){t.setSingleLine(true);t.setEllipsize(TextUtils.TruncateAt.END);}
        words.addView(title);ui.add(words,note,2);
        chevron=ui.icon(R.drawable.ic_more,ui.text);head.addView(chevron,new LinearLayout.LayoutParams(ui.dp(24),ui.dp(24)));
        head.setOnClickListener(v->toggle(!open));head.setFocusable(true);head.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);

        panel=ui.column();panel.setPadding(ui.dp(24),ui.dp(16),ui.dp(24),ui.dp(18));panel.setVisibility(View.GONE);box.addView(panel);
        pcText=stop(R.drawable.ic_pc,"Home PC");trail=new Ui.Trail(ui);panel.addView(trail,new LinearLayout.LayoutParams(-1,ui.dp(32)));
        hereText=stop(R.drawable.ic_phone,"This Pixel");panel.addView(new Ui.Trail(ui),new LinearLayout.LayoutParams(-1,ui.dp(32)));
        stop(R.drawable.ic_cloud,"Google Photos").setText("Uploads on its own. Check there.");
        messageText=ui.label("",15,ui.second,ui.regular);messageText.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);ui.add(panel,messageText,16);
        mainSlot=new FrameLayout(this);mainShown="";ui.add(panel,mainSlot,20);
        oneButton=ui.button("Get just one to test",0,ui.text,()->receive(true));oneButton.setTextSize(15);oneButton.setMinHeight(ui.dp(48));ui.add(panel,oneButton,6);
    }
    TextView stop(int icon,String name){
        LinearLayout r=ui.row();ImageView i=ui.icon(icon,ui.text);i.setBackground(ui.shape(ui.card,18,0));int p=ui.dp(15);i.setPadding(p,p,p,p);r.addView(i,new LinearLayout.LayoutParams(ui.dp(54),ui.dp(54)));
        LinearLayout w=ui.pair(name,"");LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.leftMargin=ui.dp(18);r.addView(w,lp);panel.addView(r);return (TextView)w.getChildAt(1);
    }
    /** The bar itself grows into the panel and back. */
    void toggle(boolean to){
        if(to==open)return;open=to;if(morph!=null)morph.cancel();sync();
        final FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)capsule.getLayoutParams();final int small=ui.dp(62),fromH=capsule.getHeight(),fromM=lp.leftMargin,toM=ui.dp(open?10:18);
        panel.setVisibility(View.VISIBLE);capsule.getChildAt(0).measure(View.MeasureSpec.makeMeasureSpec(root.getWidth()-2*toM,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(0,View.MeasureSpec.UNSPECIFIED));
        final int toH=open?Math.min(capsule.getChildAt(0).getMeasuredHeight(),root.getHeight()-ui.dp(28)):small;final float dimFrom=dim.getAlpha();dim.setVisibility(View.VISIBLE);
        chevron.animate().rotation(open?180:0).setDuration(300).start();panel.setAlpha(open?0:1);panel.animate().alpha(open?1:0).setDuration(open?300:160).start();
        morph=ValueAnimator.ofFloat(0,1);morph.setDuration(open?500:380);
        morph.addUpdateListener(a->{float t=a.getAnimatedFraction(),s=open?new OvershootInterpolator(.7f).getInterpolation(t):new DecelerateInterpolator(1.8f).getInterpolation(t);
            lp.height=Math.max(small,Math.round(fromH+(toH-fromH)*s));lp.leftMargin=lp.rightMargin=Math.round(fromM+(toM-fromM)*Math.min(1,s));capsule.setLayoutParams(lp);dim.setAlpha(dimFrom+((open?.55f:0)-dimFrom)*t);});
        morph.addListener(new AnimatorListenerAdapter(){boolean cancelled;public void onAnimationCancel(Animator a){cancelled=true;}
            public void onAnimationEnd(Animator a){if(cancelled)return;if(open)lp.height=-2;else{panel.setVisibility(View.GONE);dim.setVisibility(View.GONE);}capsule.setLayoutParams(lp);}});
        morph.start();
    }
    /** Writes what is really known into the bar, the panel and nothing else. */
    void sync(){
        boolean paired=client.paired(),done=paired&&!receiving&&online&&waiting==0&&media.savedCount()>0;
        String t,n;
        if(!paired){t="No PC paired";n="Scan the code on your PC";}
        else if(receiving){t=waiting>0?photos(waiting)+" waiting":"Last checks";n=stopping?"Stopping":"Coming from your PC";}
        else if(!checked){t="Looking for your PC";n="One moment";}
        else if(waiting>0){t=photos(waiting)+" waiting";n=online?"Ready on your PC":"Your PC isn’t answering";}
        else if(!online){t="Your PC isn’t answering";n="Check that it’s on and on home Wi-Fi";}
        else if(done){t="All photos are on this Pixel";n=lastDone>0?"All checked "+ago(lastDone):"Nothing waiting on your PC";}
        else{t="Nothing waiting yet";n="Your PC is ready";}
        set(title,t);set(note,n);ring.set(receiving&&total>0?Math.min(1f,(arrived+percent/100f)/total):0,done);
        set(pcText,!paired?"Not paired":waiting>0?String.format(Locale.getDefault(),"%,d waiting for this Pixel",waiting):online?"Nothing waiting":"Not answering");
        set(hereText,String.format(Locale.getDefault(),"%,d saved and checked",media.savedCount()));
        set(messageText,message);messageText.setTextColor(problem?ui.amber:ui.second);messageText.setVisibility(message.isEmpty()?View.GONE:View.VISIBLE);
        String want=!paired?"Scan pairing code":receiving?(stopping?"Stopping":"Stop"):done&&lastDone>0?"Done":"Get photos now";
        if(!want.equals(mainShown)){mainShown=want;mainSlot.removeAllViews();boolean red=want.startsWith("Get")||want.startsWith("Scan");
            mainSlot.addView(ui.button(want,red?Ui.KUMKUM:ui.neutral,Color.WHITE,()->{switch(want){case "Scan pairing code":toggle(false);scan();break;case "Stop":stopping=true;sync();break;case "Done":lastDone=0;toggle(false);break;case "Get photos now":receive(false);break;default:}}));}
        oneButton.setVisibility(paired&&!receiving&&!want.equals("Done")?View.VISIBLE:View.GONE);
        Bitmap moving=null;if(receiving&&!stopping&&open&&current!=null){moving=media.cache.get(current.key);Cell c=cells.get(current.key);if(moving==null&&c!=null&&c.picture.getDrawable() instanceof BitmapDrawable)moving=((BitmapDrawable)c.picture.getDrawable()).getBitmap();}
        trail.travel(moving);
    }
    void set(TextView v,String s){if(!s.contentEquals(v.getText()))v.setText(s);}

    // --- Photos -------------------------------------------------------------------------
    View photosPage(){
        LinearLayout l=ui.column();l.setPadding(0,ui.dp(88),0,0);
        FrameLayout bar=new FrameLayout(this);filterRow=ui.row();bar.addView(filterRow,new FrameLayout.LayoutParams(-1,-1));
        underline=new View(this);underline.setBackground(ui.shape(ui.red,2,0));bar.addView(underline,new FrameLayout.LayoutParams(ui.dp(42),ui.dp(3),Gravity.BOTTOM));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,ui.dp(76));lp.leftMargin=lp.rightMargin=ui.dp(12);l.addView(bar,lp);ui.addRule(l,0);
        drawFilters();bar.addOnLayoutChangeListener((v,a,b,c,d,e,f,g,h)->{if(c-a!=g-e)underline.setTranslationX(underlineAt(c-a));});
        scroll=new ScrollView(this);scroll.setOnScrollChangeListener((v,a,b,c,d)->nearby());scroll.addOnLayoutChangeListener((v,a,b,c,d,e,f,g,h)->v.post(this::nearby));photoList=ui.column();photoList.setPadding(0,0,0,ui.dp(28));scroll.addView(photoList);l.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        fill(false);return l;
    }
    float underlineAt(int width){float w=width/5f;return w*filter+(w-ui.dp(42))/2;}
    void drawFilters(){
        filterRow.removeAllViews();
        for(int i=0;i<5;i++){
            final int to=i;int color=i==filter?ui.red:ui.second;LinearLayout f=ui.column();f.setGravity(Gravity.CENTER);ImageView icon=ui.icon(FILTER_ICONS[i],color);f.addView(icon,new LinearLayout.LayoutParams(ui.dp(24),ui.dp(24)));
            TextView t=ui.label(FILTERS[i],13,color,ui.semibold);t.setGravity(Gravity.CENTER);t.setPadding(0,ui.dp(6),0,0);f.addView(t);f.setSelected(i==filter);f.setContentDescription("Show "+FILTERS[i]);
            ui.press(f,()->{if(to==filter)return;filter=to;shown=40;drawFilters();underline.animate().translationX(underlineAt(filterRow.getWidth())).setDuration(320).setInterpolator(new OvershootInterpolator(1f)).start();
                View hop=((LinearLayout)filterRow.getChildAt(to)).getChildAt(0);hop.animate().translationY(-ui.dp(6)).setDuration(130).withEndAction(()->hop.animate().translationY(0).setDuration(240).setInterpolator(new OvershootInterpolator(3)).start()).start();
                fill(true);scroll.scrollTo(0,0);});
            filterRow.addView(f,new LinearLayout.LayoutParams(0,-1,1));
        }
    }
    void fill(boolean pop){
        if(tab!=PHOTOS||photoList==null)return;
        StringBuilder sign=new StringBuilder().append(filter).append(shown).append(client.paired()).append(checked);for(Media.Item x:fresh)sign.append(x.key).append(x.saved);for(Media.Item x:saved)sign.append(x.key);
        if(!pop&&sign.toString().equals(drawn))return;drawn=sign.toString();
        photoList.removeAllViews();cells.clear();int order=0;
        List<Media.Item> a=new ArrayList<>(),b=new ArrayList<>();for(Media.Item x:fresh)if(x.in(filter))a.add(x);for(Media.Item x:saved)if(x.in(filter))b.add(x);
        if(!a.isEmpty()){
            section("New from your PC");Ui.Snap s=new Ui.Snap(this,ui.dp(250));s.setPadding(ui.dp(20),0,ui.dp(6),0);LinearLayout r=new LinearLayout(this);s.addView(r);
            for(Media.Item x:a){Cell c=new Cell(x,236);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(ui.dp(236),-2);lp.rightMargin=ui.dp(14);r.addView(c,lp);if(pop)c.appear(order++);}
            photoList.addView(s);
        }
        if(!b.isEmpty()){
            section("On this Pixel");LinearLayout grid=ui.column();grid.setPadding(ui.dp(20),0,ui.dp(20),0);photoList.addView(grid);int max=Math.min(shown,b.size());
            for(int i=0;i<max;i+=2){
                LinearLayout r=new LinearLayout(this);
                for(int k=0;k<2;k++){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);if(k==1)lp.leftMargin=ui.dp(14);if(i+k<max){Cell c=new Cell(b.get(i+k),170);r.addView(c,lp);if(pop&&order<12)c.appear(order++);}else r.addView(new Space(this),lp);}
                ui.add(grid,r,i==0?0:20);
            }
            if(max<b.size())ui.add(grid,ui.small("Show more",ui.card,ui.text,()->{shown+=40;fill(false);}),20);
        }
        if(a.isEmpty()&&b.isEmpty()){
            TextView t=ui.label(!client.paired()?"No PC paired yet. On the PC, open Sandook, choose Devices, then Pair Pixel.":!checked?"Looking for photos on your PC.":filter==0?"No photos here yet. New ones appear when your PC has them.":"Nothing here yet.",17,ui.second,ui.regular);
            t.setGravity(Gravity.CENTER);t.setPadding(ui.dp(40),ui.dp(64),ui.dp(40),ui.dp(44));photoList.addView(t);
            if(!client.paired()){LinearLayout w=ui.column();w.setPadding(ui.dp(20),0,ui.dp(20),0);ui.add(w,ui.button("Scan pairing code",Ui.KUMKUM,Color.WHITE,this::scan),0);photoList.addView(w);}
        }
        LinearLayout g=card(22);ui.add(g,ui.label("Google Photos",17,ui.text,ui.semibold),0);ui.add(g,ui.label("Saved here doesn’t mean backed up yet. Check in Google Photos.",15,ui.second,ui.regular),5);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-2,-2);lp.topMargin=ui.dp(16);g.addView(ui.small("Open Google Photos",ui.raised,ui.text,()->{Intent i=getPackageManager().getLaunchIntentForPackage("com.google.android.apps.photos");if(i!=null)startActivity(i);else tell("Google Photos isn’t installed","Install it from the Play Store, then turn on backup there.");}),lp);
        LinearLayout.LayoutParams out=new LinearLayout.LayoutParams(-1,-2);out.setMargins(ui.dp(20),ui.dp(30),ui.dp(20),0);photoList.addView(g,out);
        photoList.post(this::nearby);
    }
    /** Keeps only the pictures near the visible part in memory, so a long list stays light. */
    void nearby(){
        if(scroll==null||scroll.getHeight()==0)return;int from=scroll.getScrollY()-scroll.getHeight(),to=scroll.getScrollY()+2*scroll.getHeight();
        for(Cell c:cells.values()){if(!c.item.saved||c.item.uri==null||!(c.getParent() instanceof View))continue;View row=(View)c.getParent();int top=row.getTop()+(row.getParent() instanceof View?((View)row.getParent()).getTop():0);c.load(row.getHeight()>0&&top+row.getHeight()>from&&top<to);}
    }
    void section(String s){TextView t=ui.heading(s,24);t.setPadding(ui.dp(20),ui.dp(24),ui.dp(20),ui.dp(14));photoList.addView(t);}
    LinearLayout card(float radius){LinearLayout c=ui.column();c.setPadding(ui.dp(20),ui.dp(20),ui.dp(20),ui.dp(20));c.setBackground(ui.shape(ui.card,radius,0));return c;}

    /** One photo with its badge: a red arrow while it waits, a near-black tick once this Pixel checked it. */
    final class Cell extends LinearLayout{
        boolean loaded;final Media.Item item;final ImageView picture,badge;final TextView state;
        Cell(Media.Item x,int height){
            super(MainActivity.this);item=x;setOrientation(VERTICAL);FrameLayout f=new FrameLayout(MainActivity.this);f.setBackgroundColor(ui.card);ui.clip(f,20);
            picture=new ImageView(MainActivity.this);picture.setScaleType(ImageView.ScaleType.CENTER_CROP);f.addView(picture,new FrameLayout.LayoutParams(-1,-1));if(x.uri==null)media.show(x,picture);
            if(x.video){ImageView v=ui.icon(R.drawable.ic_video,Color.WHITE);FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(ui.dp(22),ui.dp(22),Gravity.BOTTOM|Gravity.START);lp.setMargins(ui.dp(12),0,0,ui.dp(11));f.addView(v,lp);}
            badge=new ImageView(MainActivity.this);badge.setBackground(ui.shape(Color.WHITE,17,0));int p=ui.dp(8);badge.setPadding(p,p,p,p);FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(ui.dp(34),ui.dp(34),Gravity.TOP|Gravity.END);lp.setMargins(0,ui.dp(11),ui.dp(11),0);f.addView(badge,lp);
            addView(f,new LayoutParams(-1,ui.dp(height)));TextView name=ui.label(said(x.when),16,ui.text,ui.semibold);name.setPadding(0,ui.dp(10),0,0);name.setMaxLines(2);addView(name);
            state=ui.label("",14.5f,ui.second,ui.regular);state.setPadding(0,ui.dp(3),0,0);addView(state);update();cells.put(x.key,this);ui.press(this,()->{if(viewer==null)viewer=new Viewer(item,picture);});
        }
        void load(boolean near){if(near==loaded)return;loaded=near;if(near)media.show(item,picture);else{picture.setTag(null);picture.setImageDrawable(null);}}
        void update(){
            badge.setImageResource(item.saved?R.drawable.ic_check:R.drawable.ic_down);badge.setImageTintList(android.content.res.ColorStateList.valueOf(item.saved?Ui.INK:Ui.KUMKUM));
            state.setText(item.saved?"Saved on this Pixel":same(item,current)&&receiving?"On its way":"Waiting on your PC");setContentDescription((item.video?"Video, ":"Photo, ")+said(item.when)+". "+state.getText());
        }
        void pop(){update();badge.setScaleX(.3f);badge.setScaleY(.3f);badge.animate().scaleX(1.22f).scaleY(1.22f).setDuration(200).withEndAction(()->badge.animate().scaleX(1).scaleY(1).setDuration(180).start()).start();}
        void appear(int n){setAlpha(0);setScaleX(.94f);setScaleY(.94f);animate().alpha(1).scaleX(1).scaleY(1).setStartDelay(50L*Math.min(n,10)).setDuration(260).withEndAction(()->animate().setStartDelay(0)).start();}
    }

    /** The photo grows from its own place to the top while the sheet rises. */
    final class Viewer{
        final FrameLayout layer=new FrameLayout(MainActivity.this);final ImageView picture=new ImageView(MainActivity.this);final ScrollView sheet=new ScrollView(MainActivity.this);final ImageView back;final Rect from=new Rect();boolean closing;
        Viewer(Media.Item x,View source){
            int[] a=new int[2],b=new int[2];source.getLocationInWindow(a);root.getLocationInWindow(b);from.set(a[0]-b[0],a[1]-b[1],a[0]-b[0]+source.getWidth(),a[1]-b[1]+source.getHeight());
            layer.setElevation(ui.dp(16));layer.setClickable(true);layer.setBackgroundColor(0);root.addView(layer,new FrameLayout.LayoutParams(-1,-1));
            picture.setScaleType(ImageView.ScaleType.CENTER_CROP);picture.setBackgroundColor(ui.card);picture.setContentDescription(x.video?"Video":"Photo");layer.addView(picture,new FrameLayout.LayoutParams(1,1));media.show(x,picture);media.sharper(x,picture);
            int photo=Math.round(root.getHeight()*.48f);LinearLayout s=ui.column();s.setPadding(ui.dp(24),ui.dp(26),ui.dp(24),ui.dp(28));GradientDrawable g=ui.shape(ui.bg,0,0);float r=ui.dp(28);g.setCornerRadii(new float[]{r,r,r,r,0,0,0,0});sheet.setBackground(g);sheet.setFillViewport(true);sheet.addView(s);
            FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,-1);lp.topMargin=photo;layer.addView(sheet,lp);
            s.addView(ui.heading(said(x.when),28));ui.add(s,ui.label(x.name,16,ui.second,ui.regular),5);
            step(s,"Home PC","Checked and stored",true,18);step(s,"This Pixel",x.saved?"Saved and checked":"Waiting on your PC",x.saved,0);
            // Never shown as done: only Google Photos itself can confirm it.
            step(s,"Google Photos","Check in Google Photos",false,0);
            back=ui.icon(R.drawable.ic_back,ui.text);back.setBackground(ui.shape(ui.bg,24,0));int p=ui.dp(12);back.setPadding(p,p,p,p);back.setContentDescription("Back");back.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);ui.press(back,this::close);
            FrameLayout.LayoutParams bl=new FrameLayout.LayoutParams(ui.dp(48),ui.dp(48));bl.setMargins(ui.dp(16),ui.dp(16),0,0);layer.addView(back,bl);
            run(true,photo+ui.dp(28));
        }
        void step(LinearLayout s,String name,String text,boolean yes,float gap){
            ui.addRule(s,gap);LinearLayout r=ui.row();r.setMinimumHeight(ui.dp(68));ImageView i=ui.icon(R.drawable.ic_check,ui.bg);int p=ui.dp(6);i.setPadding(p,p,p,p);GradientDrawable d=ui.shape(yes?ui.text:0,14,0);if(!yes){d.setStroke(ui.dp(2),ui.off);i.setImageDrawable(null);}i.setBackground(d);
            r.addView(i,new LinearLayout.LayoutParams(ui.dp(28),ui.dp(28)));LinearLayout w=ui.pair(name,text);w.setPadding(ui.dp(14),ui.dp(8),0,ui.dp(8));r.addView(w,new LinearLayout.LayoutParams(0,-2,1));r.setContentDescription(name+". "+text);s.addView(r);
        }
        void run(boolean in,int height){
            final FrameLayout.LayoutParams lp=(FrameLayout.LayoutParams)picture.getLayoutParams();final int full=root.getWidth();ValueAnimator v=ValueAnimator.ofFloat(in?0:1,in?1:0);v.setDuration(460);v.setInterpolator(new PathInterpolator(.2f,.8f,.2f,1));
            v.addUpdateListener(a->{float t=(float)a.getAnimatedValue();lp.leftMargin=Math.round(from.left*(1-t));lp.topMargin=Math.round(from.top*(1-t));lp.width=Math.round(from.width()+(full-from.width())*t);lp.height=Math.round(from.height()+(height-from.height())*t);picture.setLayoutParams(lp);ui.clip(picture,20*(1-t));
                layer.setBackgroundColor(Color.argb((int)(255*t),Color.red(ui.bg),Color.green(ui.bg),Color.blue(ui.bg)));sheet.setTranslationY(ui.dp(90)*(1-t));sheet.setAlpha(t);back.setAlpha(t);});
            if(!in)v.addListener(new AnimatorListenerAdapter(){public void onAnimationEnd(Animator a){root.removeView(layer);if(viewer==Viewer.this)viewer=null;}});
            v.start();
        }
        void close(){if(closing)return;closing=true;run(false,picture.getHeight());}
    }

    // --- Devices and settings -----------------------------------------------------------
    LinearLayout startPage(String name){LinearLayout l=ui.column();l.setPadding(ui.dp(20),ui.dp(24),ui.dp(20),ui.dp(28));l.addView(ui.heading(name,32));return l;}
    ScrollView scrolling(LinearLayout l){ScrollView s=new ScrollView(this);s.addView(l);return s;}
    View devicesPage(){
        LinearLayout l=startPage("Your devices");
        device(l,"Home PC",!client.paired()?"Not paired":online?"Awake now":checked?"Not answering":"Looking for it",!client.paired()?"Pair it in Settings":waiting>0?String.format(Locale.getDefault(),"%,d for this Pixel",waiting):online?"Nothing waiting":"Check that it’s on and on home Wi-Fi",true,20);
        int level=battery();String power=level<0?Build.MODEL:(charging()?"Charging, ":"Battery, ")+level+"%";String room;try{room=android.text.format.Formatter.formatShortFileSize(this,new Transfer(this,client).free())+" free";}catch(Exception e){room="Storage unavailable";}
        device(l,"This Pixel",power,room,false,14);return scrolling(l);
    }
    void device(LinearLayout l,String name,String line,String count,boolean pc,float gap){
        LinearLayout c=ui.row();c.setBackground(ui.shape(ui.card,24,0));c.setPadding(ui.dp(22),ui.dp(12),ui.dp(14),ui.dp(12));c.setMinimumHeight(ui.dp(158));
        LinearLayout w=ui.column();w.addView(ui.label(name,20,ui.text,ui.bold));ui.add(w,ui.label(line,15,ui.second,ui.regular),4);ui.add(w,ui.label(count,15,ui.text,ui.semibold),22);c.addView(w,new LinearLayout.LayoutParams(0,-2,1));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(ui.dp(pc?136:70),ui.dp(pc?122:134));if(!pc)lp.rightMargin=ui.dp(26);c.setClipChildren(false);c.setClipToPadding(false);c.addView(new Ui.Drawing(ui,pc),lp);c.setContentDescription(name+". "+line+". "+count);ui.add(l,c,gap);
    }
    View settingsPage(){
        LinearLayout l=startPage("Settings");ui.add(l,ui.heading("Appearance",22),26);
        LinearLayout seg=new LinearLayout(this);seg.setBackground(ui.shape(ui.card,16,0));int p=ui.dp(4);seg.setPadding(p,p,p,p);ui.add(l,seg,14);
        for(String m:new String[]{"System","Light","Dark"}){boolean on=m.equals(appearance());TextView t=ui.small(m,on?ui.raised:0,ui.text,()->{if(!m.equals(appearance())){client.prefs.edit().putString("appearance",m).apply();build();}});t.setSelected(on);t.setBackground(ui.shape(on?ui.raised:0,13,0));t.setPadding(ui.dp(4),ui.dp(6),ui.dp(4),ui.dp(6));seg.addView(t,new LinearLayout.LayoutParams(0,-2,1));}
        ui.add(l,ui.heading("Paired PC",22),34);LinearLayout c=card(22);ui.add(l,c,14);
        if(!client.paired()){
            c.addView(ui.pair("No PC paired","Open Sandook on your PC, choose Devices, then Pair Pixel."));ui.add(c,ui.button("Scan pairing code",Ui.KUMKUM,Color.WHITE,this::scan),18);ui.add(c,ui.small("Paste code instead",ui.raised,ui.text,this::paste),10);
        }else{
            c.addView(ui.pair("Home PC",online?"Connected on home Wi-Fi":checked?"Not answering":"Looking for it"));LinearLayout r=new LinearLayout(this);
            if(forgetting){ui.add(c,ui.label("Photos already saved on this Pixel stay here. Remove this Pixel on the PC too, under Devices.",15,ui.text,ui.regular),14);two(r,ui.small("Keep PC",ui.raised,ui.text,()->{forgetting=false;drawPage(0);}),ui.small("Forget PC",ui.text,ui.bg,this::forget));}
            else two(r,ui.small("Pair another",ui.raised,ui.text,()->dialog("Pair another PC").setMessage("On the other PC, open Sandook, choose Devices, then Pair Pixel. It replaces this one.").setPositiveButton("Scan code",(d,i)->scan()).setNeutralButton("Paste code",(d,i)->paste()).setNegativeButton("Cancel",null).show()),ui.small("Forget PC",ui.raised,ui.text,()->{forgetting=true;drawPage(0);}));
            ui.add(c,r,18);
        }
        ui.add(l,ui.heading("Updates",22),34);String repo=client.prefs.getString("repository","");LinearLayout r=ui.row();r.setMinimumHeight(ui.dp(72));r.addView(ui.pair("GitHub repository",repo.isEmpty()?"Not set":repo),new LinearLayout.LayoutParams(0,-2,1));r.addView(ui.icon(R.drawable.ic_next,ui.text),new LinearLayout.LayoutParams(ui.dp(24),ui.dp(24)));ui.press(r,this::repo);r.setContentDescription("GitHub repository. "+(repo.isEmpty()?"Not set":repo));ui.add(l,r,4);ui.addRule(l,0);
        ui.add(l,ui.button("Check for updates",ui.card,ui.text,this::updates),16);ui.add(l,ui.label("Version "+version(),15,ui.second,ui.regular),16);return scrolling(l);
    }
    void two(LinearLayout r,View a,View b){r.addView(a,new LinearLayout.LayoutParams(0,-1,1));LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-1,1);lp.leftMargin=ui.dp(10);r.addView(b,lp);}
    void forget(){if(receiving){tell("Photos are arriving","Stop the transfer first.");return;}client.forget();online=false;checked=false;forgetting=false;waiting=0;lastDone=0;message="";fresh=new ArrayList<>();drawPage(0);}

    // --- Talking to the PC --------------------------------------------------------------
    interface Job{void run()throws Exception;}
    int greet()throws Exception{Transfer t=new Transfer(this,client);return client.heartbeat(t.free(),battery(),charging()).optInt("pending",-1);}
    /** Shows the list from the PC. "pending" counts everything; the list itself holds the first 50. */
    void take(JSONArray files,int pending){List<Media.Item> list=media.waiting(files);ui(()->{online=checked=true;fresh=list;waiting=Math.max(pending,list.size());});}
    void loadSaved(){if(executor.isShutdown()||receiving)return;executor.execute(()->{List<Media.Item> s=media.saved();ui(()->{if(receiving)return;saved=s;fill(false);sync();});});}
    void refresh(){
        if(!client.paired()||receiving||checking)return;checking=true;String before=online+"/"+waiting+"/"+checked;
        executor.execute(()->{
            try{int pending=greet();take(client.manifest(),pending);}catch(Exception e){ui(()->{online=false;checked=true;});}
            ui(()->{checking=false;if(receiving)return;if(tab==PHOTOS)fill(false);else if(!forgetting&&!(online+"/"+waiting+"/"+checked).equals(before)&&viewer==null)drawPage(0);sync();});
        });
    }
    void receive(boolean one){
        if(!client.paired()||receiving)return;
        if(Build.VERSION.SDK_INT<=28&&checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)!=PackageManager.PERMISSION_GRANTED){pendingOne=one;requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE},11);return;}
        receiving=true;stopping=false;problem=false;message="";arrived=percent=0;total=one?1:Math.max(1,waiting);root.setKeepScreenOn(true);sync();
        executor.execute(()->{
            String end;boolean bad=false;
            try{
                int pending=greet();JSONArray files=client.manifest();take(files,pending);ui(()->{total=one?1:Math.max(1,Math.min(waiting,fresh.size()));current=next();fill(false);Cell c=current==null?null:cells.get(current.key);if(c!=null)c.update();sync();});
                int n=new Transfer(this,client).run(one,this::progress);
                end=n==0?"Nothing was waiting on your PC.":(n==1?"1 photo":String.format(Locale.getDefault(),"%,d photos",n))+" saved and checked on this Pixel.";
            }catch(Stopped s){end="Stopped. What has arrived is safe, and the rest continues from here next time.";
            }catch(Exception e){end=plain(e);bad=true;}
            boolean lost=false;try{take(client.manifest(),greet());}catch(Exception e){lost=true;}
            List<Media.Item> here=media.saved();final String text=end;final boolean wrong=bad,gone=lost;
            ui(()->{receiving=stopping=false;current=null;root.setKeepScreenOn(false);message=text;problem=wrong;if(gone)online=false;if(!wrong&&!gone&&waiting==0)lastDone=System.currentTimeMillis();saved=here;
                if(tab==PHOTOS)fill(false);else if(viewer==null)drawPage(0);sync();});
        });
    }
    static boolean same(Media.Item a,Media.Item b){return a==b||a!=null&&b!=null&&a.key.equals(b.key);}
    Media.Item next(){for(Media.Item x:fresh)if(!x.saved)return x;return null;}
    /** Called by Transfer while a file arrives and once more when it has been saved and checked. Both name the file, so a tick never lands on another photo. */
    void progress(String text,int part){
        final String saidDone="Verified on Pixel: ";final boolean done=text.startsWith(saidDone);final String name=done?text.substring(saidDone.length()):text;
        ui(()->{
            Media.Item x=null;for(Media.Item y:fresh)if(!y.saved&&y.name.equals(name)){x=y;break;}
            if(done){arrived++;percent=0;waiting=Math.max(0,waiting-1);if(x!=null){x.saved=true;Cell c=cells.get(x.key);if(c!=null){c.item.saved=true;c.pop();}}x=arrived<total?next():null;}else percent=part;
            if(!same(x,current)){Media.Item old=current;current=x;for(Media.Item y:new Media.Item[]{old,x}){Cell c=y==null?null:cells.get(y.key);if(c!=null)c.update();}}
            sync();
        });
        if(stopping)throw new Stopped();
    }

    static String plain(Exception e){
        if(e instanceof javax.net.ssl.SSLException&&String.valueOf(e.getMessage()).contains("does not match"))return "This is not the PC you paired with. Pair it again in Settings.";
        String said=String.valueOf(e.getMessage());
        if(e instanceof java.net.ProtocolException||e instanceof java.io.EOFException||said.startsWith("unexpected end of stream")||said.startsWith("Incomplete transfer"))return "The connection to your PC was lost. What has arrived is safe, and the rest continues from here next time.";
        if(e instanceof java.net.SocketException||e instanceof java.net.SocketTimeoutException||e instanceof java.net.UnknownHostException||e instanceof javax.net.ssl.SSLException)return "Your PC isn’t answering. Check that it’s on and connected to home Wi-Fi.";
        return e.getMessage()==null?"Something went wrong. Try again.":e.getMessage();
    }
    int battery(){BatteryManager b=(BatteryManager)getSystemService(BATTERY_SERVICE);int n=b.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);return n>=0&&n<=100?n:-1;}
    boolean charging(){return ((BatteryManager)getSystemService(BATTERY_SERVICE)).isCharging();}
    String version(){try{return getPackageManager().getPackageInfo(getPackageName(),0).versionName;}catch(Exception e){return "unknown";}}

    // --- Pairing and updates ------------------------------------------------------------
    AlertDialog.Builder dialog(String title){return new AlertDialog.Builder(this,ui.dark?android.R.style.Theme_DeviceDefault_Dialog_Alert:android.R.style.Theme_DeviceDefault_Light_Dialog_Alert){
        @Override public AlertDialog show(){AlertDialog d=super.show();for(int b:new int[]{AlertDialog.BUTTON_POSITIVE,AlertDialog.BUTTON_NEGATIVE,AlertDialog.BUTTON_NEUTRAL})if(d.getButton(b)!=null)d.getButton(b).setTextColor(ui.red);return d;}}.setTitle(title);}
    void tell(String title,String text){dialog(title).setMessage(text).setPositiveButton("OK",null).show();}
    /** A short job with a waiting box, so its answer is always seen. */
    void work(String intro,String failed,Job job){
        if(receiving){tell("Photos are arriving","Wait until they are here, or stop the transfer first.");return;}
        AlertDialog wait=dialog(intro).setMessage("One moment.").setCancelable(false).show();
        executor.execute(()->{try{job.run();ui(wait::dismiss);}catch(Exception e){ui(()->{wait.dismiss();tell(failed,plain(e));});}});
    }
    void pair(String s){work("Connecting to your PC","Not paired",()->{client.pair(s);int pending=greet();take(client.manifest(),pending);ui(()->{message="";problem=false;lastDone=0;forgetting=false;tab=PHOTOS;drawPage(0);tell("Paired","This Pixel can now get photos from your PC.");});});}
    void scan(){if(receiving){tell("Photos are arriving","Stop the transfer first.");return;}if(checkSelfPermission(android.Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{android.Manifest.permission.CAMERA},10);return;}startActivityForResult(new Intent(this,ScannerActivity.class),12);}
    FrameLayout field(EditText e){FrameLayout f=new FrameLayout(this);FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,-2);lp.leftMargin=lp.rightMargin=ui.dp(20);f.addView(e,lp);return f;}
    void paste(){EditText e=new EditText(this);e.setTextColor(ui.text);e.setHintTextColor(ui.second);e.setHint("PB1|https://…");e.setSingleLine(false);dialog("Paste pairing code").setView(field(e)).setPositiveButton("Connect",(d,i)->pair(e.getText().toString())).setNegativeButton("Cancel",null).show();}
    @Override protected void onActivityResult(int req,int result,Intent i){super.onActivityResult(req,result,i);if(req==12&&result==RESULT_OK&&i!=null)pair(i.getStringExtra("code"));}
    @Override public void onRequestPermissionsResult(int req,String[] p,int[] results){
        super.onRequestPermissionsResult(req,p,results);if(results.length==0)return;
        if(results[0]==PackageManager.PERMISSION_GRANTED){if(req==10)scan();if(req==11)receive(pendingOne);}
        else if(req==10)tell("No camera","Without the camera you can still use Paste code instead, in Settings.");else tell("No storage access","Sandook needs it to save photos in the camera folder. Allow it in Android’s settings for Sandook.");
    }
    void repo(){EditText e=new EditText(this);e.setTextColor(ui.text);e.setHintTextColor(ui.second);e.setSingleLine(true);e.setHint("owner/repository");e.setText(client.prefs.getString("repository",""));dialog("GitHub repository").setView(field(e)).setPositiveButton("Save",(d,i)->{String r=e.getText().toString().trim();if(r.isEmpty()||Updates.validRepo(r)){client.prefs.edit().putString("repository",r).apply();if(tab==SETTINGS)drawPage(0);}else tell("Not saved","Write it as owner/repository.");}).setNegativeButton("Cancel",null).show();}
    void updates(){
        String repo=client.prefs.getString("repository","");if(!Updates.validRepo(repo)){tell("No repository","Set the GitHub repository first.");return;}
        work("Checking for updates","Could not check",()->{Updates.Release r=Updates.latest(this,repo);ui(()->{if(r==null)tell("Up to date","Version "+version()+" is the newest one.");else dialog("Update "+r.version).setMessage("Sandook downloads and checks it, then Android asks you to install it.").setNegativeButton("Cancel",null).setPositiveButton("Download",(d,i)->download(r)).show();});});
    }
    void download(Updates.Release r){
        if(Build.VERSION.SDK_INT>=26&&!getPackageManager().canRequestPackageInstalls()){startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+getPackageName())));Toast.makeText(this,"Allow installs from Sandook, then check again.",Toast.LENGTH_LONG).show();return;}
        work("Downloading "+r.version,"Not updated",()->{Updates.download(this,r);ui(()->{try{startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse("content://com.photobridge.gateway.update/update.apk"),"application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));}catch(Exception e){tell("Not updated","Android’s installer did not open.");}});});
    }

    // --- Words --------------------------------------------------------------------------
    static String photos(int n){return n==1?"1 photo":String.format(Locale.getDefault(),"%,d photos",n);}
    static String ago(long t){long m=(System.currentTimeMillis()-t)/60000;return m<1?"just now":m==1?"1 minute ago":m<60?m+" minutes ago":"earlier";}
    /** Photos have no names, so their date and time is the title. */
    String said(long t){
        if(t==0)return "No date";Calendar day=Calendar.getInstance(),now=Calendar.getInstance(),before=Calendar.getInstance();day.setTimeInMillis(t);before.add(Calendar.DATE,-1);
        String time=android.text.format.DateFormat.getTimeFormat(this).format(new Date(t));boolean year=day.get(Calendar.YEAR)==now.get(Calendar.YEAR);
        if(year&&day.get(Calendar.DAY_OF_YEAR)==now.get(Calendar.DAY_OF_YEAR))return "Today, "+time;
        if(day.get(Calendar.YEAR)==before.get(Calendar.YEAR)&&day.get(Calendar.DAY_OF_YEAR)==before.get(Calendar.DAY_OF_YEAR))return "Yesterday, "+time;
        return new SimpleDateFormat(year?"d MMM":"d MMM yyyy",Locale.getDefault()).format(new Date(t))+", "+time;
    }
}
