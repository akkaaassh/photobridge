package com.photobridge.gateway;

import android.content.*;
import android.database.Cursor;
import android.graphics.*;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.util.*;
import android.widget.ImageView;
import org.json.*;
import java.io.*;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;

/** What the screens show: photos waiting on the PC and photos this app saved. Only reads; Transfer does the saving. */
final class Media {
    static final class Item {
        String key,sha,name;long when,id;boolean video,live,edited,saved;Uri uri;
        boolean raw(){return name.toLowerCase(Locale.US).matches(".*\\.(dng|raw|cr2|cr3|arw|nef|raf|rw2)");}
        boolean in(int filter){return filter==0||filter==1&&video||filter==2&&live||filter==3&&edited||filter==4&&raw();}
    }
    final Context context;final Client client;final SharedPreferences journal,details;final File folder;
    final ExecutorService pool=Executors.newFixedThreadPool(3);final Handler main=new Handler(Looper.getMainLooper());
    final LruCache<String,Bitmap> cache=new LruCache<String,Bitmap>((int)(Runtime.getRuntime().maxMemory()/8)){@Override protected int sizeOf(String k,Bitmap b){return b.getByteCount();}};
    Media(Context c,Client cl){context=c;client=cl;journal=c.getSharedPreferences("receipts",Context.MODE_PRIVATE);details=c.getSharedPreferences("details",Context.MODE_PRIVATE);folder=new File(c.getCacheDir(),"previews");}

    /** Files this app saved and checked. The journal is written only after the checksum matched. */
    int savedCount(){return journal.getAll().size();}

    List<Item> waiting(JSONArray files){
        List<Item> list=new ArrayList<>();Set<String> keep=new HashSet<>();SharedPreferences.Editor edit=details.edit();
        SimpleDateFormat iso=new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss",Locale.US);
        for(int i=0;i<files.length();i++){
            JSONObject f=files.optJSONObject(i);if(f==null)continue;Item x=new Item();
            x.sha=f.optString("sha");if(!x.sha.matches("[a-f0-9]{64}"))continue;
            x.key="pc:"+x.sha;x.name=f.optString("name");x.video="Video".equals(f.optString("kind"));x.live=f.optBoolean("live");x.edited=f.optBoolean("edited");
            try{String d=f.optString("media_date");x.when=iso.parse(d.length()>19?d.substring(0,19):d).getTime();}catch(Exception ignored){}
            // Android guesses the time of photos without a time zone, so the PC's date is remembered for later.
            if(x.when>0)edit.putLong("t:"+x.sha,x.when);
            if(x.live||x.edited)edit.putString(x.sha,(x.live?"l":"")+(x.edited?"e":""));
            keep.add(x.sha+".jpg");list.add(x);
        }
        edit.apply();
        File[] old=folder.listFiles();if(old!=null)for(File f:old)if(!keep.contains(f.getName()))f.delete();
        return list;
    }

    /** Photos in the camera folder that this app put there, newest first. */
    List<Item> saved(){
        Map<String,String> names=new HashMap<>();for(Map.Entry<String,?> e:journal.getAll().entrySet())names.put(String.valueOf(e.getValue()),e.getKey());
        List<Item> list=new ArrayList<>();if(names.isEmpty())return list;
        boolean ten=Build.VERSION.SDK_INT>=29;
        for(int kind=0;kind<2;kind++){
            Uri from=kind==0?MediaStore.Images.Media.EXTERNAL_CONTENT_URI:MediaStore.Video.Media.EXTERNAL_CONTENT_URI;
            String[] want={MediaStore.MediaColumns._ID,MediaStore.MediaColumns.DISPLAY_NAME,"datetaken",MediaStore.MediaColumns.DATE_MODIFIED};
            try(Cursor c=context.getContentResolver().query(from,want,ten?MediaStore.MediaColumns.RELATIVE_PATH+"=?":MediaStore.MediaColumns.DATA+" LIKE ?",new String[]{ten?"DCIM/Camera/":"%/DCIM/Camera/%"},null)){
                while(c!=null&&c.moveToNext()){
                    String name=c.getString(1),sha=names.get(name);if(sha==null)continue;
                    Item x=new Item();x.id=c.getLong(0);x.uri=ContentUris.withAppendedId(from,x.id);x.key=x.uri.toString();x.sha=sha;x.saved=true;x.video=kind==1;
                    x.name=name.replaceFirst("__[a-f0-9]{16}(?=\\.|$)","");x.when=c.isNull(2)||c.getLong(2)==0?c.getLong(3)*1000:c.getLong(2);
                    x.when=details.getLong("t:"+sha,x.when);String d=details.getString(sha,"");x.live=d.contains("l");x.edited=d.contains("e");list.add(x);
                }
            }catch(SecurityException noPermissionYet){}
        }
        Collections.sort(list,(a,b)->Long.compare(b.when,a.when));return list;
    }

    void show(Item x,ImageView view){
        view.setTag(x.key);Bitmap ready=cache.get(x.key);view.setImageBitmap(ready);if(ready!=null||pool.isShutdown())return;
        pool.execute(()->{Bitmap b=null;try{b=x.uri==null?fromPC(x):fromHere(x,480);}catch(Exception noPreview){}
            final Bitmap done=b;if(done==null)return;
            main.post(()->{cache.put(x.key,done);if(x.key.equals(view.getTag())){view.setImageBitmap(done);view.setAlpha(0f);view.animate().alpha(1f).setDuration(180).start();}});});
    }
    /** A larger preview for the opened photo. It is not kept. */
    void sharper(Item x,ImageView view){
        if(x.uri==null||Build.VERSION.SDK_INT<29||pool.isShutdown())return;
        pool.execute(()->{try{Bitmap b=fromHere(x,1280);main.post(()->{if(x.key.equals(view.getTag()))view.setImageBitmap(b);});}catch(Exception keepSmall){}});
    }
    private Bitmap fromHere(Item x,int side)throws Exception{
        ContentResolver cr=context.getContentResolver();
        if(Build.VERSION.SDK_INT>=29)return cr.loadThumbnail(x.uri,new Size(side,side),null);
        return x.video?MediaStore.Video.Thumbnails.getThumbnail(cr,x.id,MediaStore.Video.Thumbnails.MINI_KIND,null):MediaStore.Images.Thumbnails.getThumbnail(cr,x.id,MediaStore.Images.Thumbnails.MINI_KIND,null);
    }
    private Bitmap fromPC(Item x)throws Exception{
        File f=new File(folder,x.sha+".jpg");
        if(!f.exists()){
            javax.net.ssl.HttpsURLConnection c=client.request("/v1/thumb/"+x.sha);
            try{
                if(c.getResponseCode()!=200)return null;
                ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] b=new byte[16384];int n;
                try(InputStream in=c.getInputStream()){while((n=in.read(b))!=-1){if(out.size()+n>4*1024*1024)return null;out.write(b,0,n);}}
                folder.mkdirs();File part=new File(folder,x.sha+"."+Thread.currentThread().getId());
                try(FileOutputStream o=new FileOutputStream(part)){o.write(out.toByteArray());}
                if(!part.renameTo(f))part.delete();
                return BitmapFactory.decodeByteArray(out.toByteArray(),0,out.size());
            }finally{c.disconnect();}
        }
        return BitmapFactory.decodeFile(f.getPath());
    }
}
