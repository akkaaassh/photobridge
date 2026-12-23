package com.photobridge.gateway;

import android.animation.*;
import android.app.Activity;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.os.Build;
import android.provider.Settings;
import android.view.*;
import android.view.animation.*;
import android.widget.*;

/** Colours, type and small parts of the Sandook look. */
final class Ui {
    static final int KUMKUM=0xffB0182B,INK=0xff1F1D1B;
    final Activity a;final boolean dark,still;final Typeface regular,semibold,bold;
    final int red,bg,card,raised,text,second,line,off,neutral,amber,shell;
    Ui(Activity a,boolean dark){
        this.a=a;this.dark=dark;still=Settings.Global.getFloat(a.getContentResolver(),Settings.Global.ANIMATOR_DURATION_SCALE,1f)==0f;
        red=dark?0xffFF7583:KUMKUM;bg=dark?0xff121110:0xffFFFFFF;card=dark?0xff211F1D:0xffF3F0EC;raised=dark?0xff45403C:0xffFFFFFF;text=dark?0xffF6F3F0:INK;second=dark?0xffA8A19B:0xff6B6560;
        line=dark?0xff2C2927:0xffEBE8E5;off=dark?0xff5A544F:0xffA39C95;neutral=0xff4A4541;amber=dark?0xffF2B84B:0xff9A5B00;shell=dark?0xff6A635D:0xff2B2826;
        regular=face(400);semibold=face(600);bold=face(700);
    }
    private Typeface face(int weight){
        if(Build.VERSION.SDK_INT>=26)return new Typeface.Builder(a.getAssets(),"Figtree.ttf").setFontVariationSettings("'wght' "+weight).build();
        return Typeface.create(Typeface.createFromAsset(a.getAssets(),"Figtree.ttf"),weight>500?Typeface.BOLD:Typeface.NORMAL);
    }
    int dp(float n){return Math.round(n*a.getResources().getDisplayMetrics().density);}
    GradientDrawable shape(int fill,float radius,int stroke){GradientDrawable d=new GradientDrawable();d.setColor(fill);d.setCornerRadius(dp(radius));if(stroke!=0)d.setStroke(dp(1),stroke);return d;}
    TextView label(CharSequence s,float size,int color,Typeface face){TextView t=new TextView(a);t.setText(s);t.setTextSize(size);t.setTextColor(color);t.setTypeface(face);t.setIncludeFontPadding(false);t.setLineSpacing(0,1.2f);return t;}
    TextView heading(String s,float size){TextView t=label(s,size,text,bold);t.setLetterSpacing(size>30?-.025f:-.017f);if(Build.VERSION.SDK_INT>=28)t.setAccessibilityHeading(true);return t;}
    LinearLayout column(){LinearLayout l=new LinearLayout(a);l.setOrientation(LinearLayout.VERTICAL);return l;}
    LinearLayout row(){LinearLayout l=new LinearLayout(a);l.setGravity(Gravity.CENTER_VERTICAL);return l;}
    void add(LinearLayout p,View v,float gap){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(gap);p.addView(v,lp);}
    View rule(){View v=new View(a);v.setBackgroundColor(line);v.setMinimumHeight(dp(1));return v;}
    void addRule(LinearLayout p,float gap){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,Math.max(1,dp(1)));lp.topMargin=dp(gap);p.addView(rule(),lp);}
    ImageView icon(int res,int color){ImageView v=new ImageView(a);v.setImageResource(res);v.setImageTintList(ColorStateList.valueOf(color));v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);return v;}
    /** Name and second line, read out together. */
    LinearLayout pair(String name,String note){LinearLayout l=column();l.addView(label(name,17,text,semibold));add(l,label(note,15,second,regular),3);return l;}

    void press(View v,Runnable action){
        v.setClickable(true);v.setFocusable(true);v.setOnClickListener(w->action.run());
        v.setOnTouchListener((w,e)->{
            int k=e.getActionMasked();
            if(k==MotionEvent.ACTION_DOWN)w.animate().scaleX(.955f).scaleY(.955f).setDuration(90).setInterpolator(new DecelerateInterpolator()).start();
            else if(k==MotionEvent.ACTION_UP||k==MotionEvent.ACTION_CANCEL)w.animate().scaleX(1).scaleY(1).setDuration(280).setInterpolator(new OvershootInterpolator(2.2f)).start();
            return false;});
        v.setAccessibilityDelegate(new View.AccessibilityDelegate(){@Override public void onInitializeAccessibilityNodeInfo(View h,android.view.accessibility.AccessibilityNodeInfo i){super.onInitializeAccessibilityNodeInfo(h,i);i.setClassName(Button.class.getName());}});
    }
    TextView button(String s,int fill,int color,Runnable action){TextView t=label(s,17,color,bold);t.setGravity(Gravity.CENTER);t.setMinHeight(dp(54));t.setPadding(dp(16),dp(8),dp(16),dp(8));t.setBackground(shape(fill,16,0));press(t,action);return t;}
    TextView small(String s,int fill,int color,Runnable action){TextView t=button(s,fill,color,action);t.setTextSize(15);t.setMinHeight(dp(48));return t;}
    void clip(View v,float radius){final int r=dp(radius);v.setOutlineProvider(new ViewOutlineProvider(){public void getOutline(View w,Outline o){o.setRoundRect(0,0,w.getWidth(),w.getHeight(),r);}});v.setClipToOutline(true);}

    /** Real progress, or a filled tick when everything has arrived. */
    static final class Ring extends View{
        final Ui ui;final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);final Drawable arrow,check;float part;boolean done;
        Ring(Ui ui){super(ui.a);this.ui=ui;arrow=ui.a.getDrawable(R.drawable.ic_down).mutate();check=ui.a.getDrawable(R.drawable.ic_check).mutate();arrow.setTint(ui.text);check.setTint(Color.WHITE);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        void set(float value,boolean finished){if(part==value&&done==finished)return;part=value;done=finished;invalidate();}
        @Override protected void onDraw(Canvas c){
            float w=getWidth(),s=ui.dp(4),in=s/2;RectF r=new RectF(in,in,w-in,w-in);
            p.setStyle(done?Paint.Style.FILL:Paint.Style.STROKE);p.setStrokeWidth(s);p.setStrokeCap(Paint.Cap.ROUND);p.setColor(done?KUMKUM:ui.line);c.drawCircle(w/2,w/2,done?w/2:w/2-in,p);
            if(!done&&part>0){p.setColor(ui.red);c.drawArc(r,-90,Math.max(3,360*part),false,p);}
            int i=Math.round(w*.24f);Drawable d=done?check:arrow;d.setBounds(i,i,(int)w-i,(int)w-i);d.draw(c);
        }
    }
    /** The dotted line. The photo that is really being received travels down it. */
    static final class Trail extends View{
        final Ui ui;final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);Bitmap photo;ValueAnimator run;float at;
        Trail(Ui ui){super(ui.a);this.ui=ui;setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        void travel(Bitmap b){
            photo=ui.still?null:b;
            if(photo!=null&&run==null&&isAttachedToWindow()){run=ValueAnimator.ofFloat(0,1);run.setDuration(1100);run.setRepeatCount(ValueAnimator.INFINITE);run.setInterpolator(new LinearInterpolator());run.addUpdateListener(x->{at=(float)x.getAnimatedValue();invalidate();});run.start();}
            if(photo==null&&run!=null){run.cancel();run=null;invalidate();}
        }
        @Override protected void onDetachedFromWindow(){if(run!=null){run.cancel();run=null;}super.onDetachedFromWindow();}
        @Override protected void onDraw(Canvas c){
            p.setAlpha(255);p.setColor(ui.second);float x=ui.dp(27),h=getHeight();for(float y=ui.dp(5);y<h-ui.dp(3);y+=ui.dp(8))c.drawCircle(x,y,ui.dp(1.1f),p);
            if(photo==null||run==null)return;
            float s=ui.dp(26),y=-s/2+at*h;p.setAlpha((int)(255*Math.min(1,5*Math.min(at,1-at))));
            int side=Math.min(photo.getWidth(),photo.getHeight()),l=(photo.getWidth()-side)/2,t=(photo.getHeight()-side)/2;
            Path round=new Path();RectF to=new RectF(x-s/2,y,x+s/2,y+s);round.addRoundRect(to,ui.dp(7),ui.dp(7),Path.Direction.CW);c.save();c.clipPath(round);c.drawBitmap(photo,new Rect(l,t,l+side,t+side),to,p);c.restore();
        }
    }
    /** The simple pictures of the PC and the phone. */
    static final class Drawing extends View{
        final Ui ui;final boolean pc;final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        Drawing(Ui ui,boolean pc){super(ui.a);this.ui=ui;this.pc=pc;if(!pc)setRotation(8);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        private void box(Canvas c,float l,float t,float r,float b,float round,int color){p.setColor(color);c.drawRoundRect(ui.dp(l),ui.dp(t),ui.dp(r),ui.dp(b),ui.dp(round),ui.dp(round),p);}
        private void hills(Canvas c,float l,float t,float r,float b,int color){
            float w=r-l,h=b-t;float[] q={0,.72f,.28f,.42f,.5f,.68f,.68f,.52f,1,.86f,1,1,0,1};Path a=new Path();
            for(int i=0;i<q.length;i+=2){float x=ui.dp(l+q[i]*w),y=ui.dp(t+q[i+1]*h);if(i==0)a.moveTo(x,y);else a.lineTo(x,y);}a.close();p.setColor(color);c.drawPath(a,p);
        }
        @Override protected void onDraw(Canvas c){
            if(pc){box(c,0,8,136,96,10,ui.shell);box(c,55,96,81,114,0,0xff8C857E);box(c,39,114,97,121,4,ui.shell);box(c,7,15,129,89,5,0xffF0CA6B);hills(c,7,15,129,86,KUMKUM);p.setColor(KUMKUM);c.drawRoundRect(ui.dp(7),ui.dp(80),ui.dp(129),ui.dp(89),ui.dp(5),ui.dp(5),p);p.setColor(Color.WHITE);c.drawCircle(ui.dp(108),ui.dp(35),ui.dp(9),p);}
            else{box(c,0,0,70,134,15,ui.shell);box(c,6,16,64,122,5,0xffBFD9E6);hills(c,6,16,64,118,0xff3D7D8F);box(c,6,108,64,122,5,0xff3D7D8F);box(c,25,6,45,10,2,0xff8C857E);p.setColor(0xffF0CA6B);c.drawCircle(ui.dp(46),ui.dp(42),ui.dp(9),p);}
        }
    }
    /** A row of photos that stops with one at the edge. */
    static final class Snap extends HorizontalScrollView{
        final int step;boolean flung;
        Snap(Context c,int step){super(c);this.step=step;setHorizontalScrollBarEnabled(false);setClipToPadding(false);setOverScrollMode(OVER_SCROLL_NEVER);}
        private void to(float x){smoothScrollTo(Math.round(x/step)*step,0);}
        @Override public void fling(int v){flung=true;float x=getScrollX()+v*.22f;if(Math.abs(v)>400&&Math.round(x/step)==Math.round((float)getScrollX()/step))x+=Math.signum(v)*step*.5f;to(x);}
        @Override public boolean onTouchEvent(MotionEvent e){flung=false;boolean r=super.onTouchEvent(e);int k=e.getActionMasked();if((k==MotionEvent.ACTION_UP||k==MotionEvent.ACTION_CANCEL)&&!flung)to(getScrollX());return r;}
    }
}
