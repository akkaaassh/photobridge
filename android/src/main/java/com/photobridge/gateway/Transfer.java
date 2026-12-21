package com.photobridge.gateway;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.media.MediaScannerConnection;
import org.json.*;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.Locale;

final class Transfer {
    interface Progress {void show(String text,int percent);}
    static final long RESERVE=5L*1024*1024*1024, BATCH=5L*1024*1024*1024;
    final Context context;final Client client;final File staging;final SharedPreferences journal;
    Transfer(Context c,Client cl)throws IOException{context=c;client=cl;File base=c.getExternalFilesDir(null);if(base==null)throw new IOException("Storage unavailable");staging=new File(base,"staging");if(!staging.exists()&&!staging.mkdirs())throw new IOException("Cannot create staging folder");journal=c.getSharedPreferences("receipts",Context.MODE_PRIVATE);}
    long free(){return staging.getUsableSpace();}
    static String filename(String name,String sha){
        String safe=name.replaceAll("[^A-Za-z0-9._ -]","_").replaceAll("^\\.+","");int dot=safe.lastIndexOf('.');
        String ext=dot>0?safe.substring(dot):"";String stem=dot>0?safe.substring(0,dot):safe;if(stem.length()>100)stem=stem.substring(0,100);if(stem.isEmpty())stem="media";
        return stem+"__"+sha.substring(0,16)+ext;
    }
    int run(boolean one,Progress p)throws Exception{
        JSONArray files=client.manifest();int count=0;long total=0;
        for(int i=0;i<files.length();i++){
            JSONObject f=files.getJSONObject(i);long size=f.getLong("size");if(size<1)continue;
            if(!one&&size>BATCH-total){if(count==0)throw new IOException("First file exceeds the 5 GB batch limit. Use one-file transfer.");break;}
            String sha=f.getString("sha");if(!sha.matches("[a-f0-9]{64}"))throw new IOException("Invalid file identity");String mime=f.getString("mime");
            if(!(mime.startsWith("image/")||mime.startsWith("video/")))throw new IOException("Unsupported media format: "+f.getString("name"));
            String name=filename(f.getString("name"),sha);
            if(!alreadySaved(f,name,sha)){
                File part=new File(staging,sha+".part");long existing=part.exists()?part.length():0;
                if(existing>size){if(!part.delete())throw new IOException("Cannot reset staging file");existing=0;}
                if(free()<RESERVE+size+(size-existing))throw new IOException("Not enough free space to safely transfer this file (5 GB reserve).");
                download(f,part,p);
                publish(f,part,name,sha);
                if(!part.delete())part.deleteOnExit();
            }
            // Only a verified local media copy may cause a server receipt.
            journal.edit().putString(sha,name).commit();
            client.receipt(sha,size);count++;total+=size;p.show("Verified on Pixel: "+f.getString("name"),100);
            if(one||total>=BATCH)break;
        }
        return count;
    }
    void download(JSONObject f,File part,Progress p)throws Exception{
        String sha=f.getString("sha");long size=f.getLong("size"),offset=part.exists()?part.length():0;
        if(offset<size){
            javax.net.ssl.HttpsURLConnection c=client.request("/v1/file/"+sha);
            if(offset>0)c.setRequestProperty("Range","bytes="+offset+"-");
            try {
                int status=c.getResponseCode();
                if(offset>0&&(status!=206||!String.valueOf(c.getHeaderField("Content-Range")).equals("bytes "+offset+"-"+(size-1)+"/"+size)))throw new IOException("Server rejected resume");
                if(offset==0&&status!=200)throw new IOException("Download failed ("+status+")");
                try(InputStream in=c.getInputStream();FileOutputStream out=new FileOutputStream(part,offset>0)){
                    byte[] buf=new byte[256*1024];int n;long received=offset,last=0;
                    while((n=in.read(buf))!=-1){received+=n;if(received>size)throw new IOException("Oversize response");out.write(buf,0,n);long now=System.currentTimeMillis();if(now-last>300){p.show(f.getString("name"),(int)(received*100/size));last=now;}}out.getFD().sync();if(received!=size)throw new IOException("Incomplete transfer; tap Sync to resume");
                }
            }finally{c.disconnect();}
        }
        if(part.length()!=size||!Client.sha(new FileInputStream(part)).equals(sha)){part.delete();throw new IOException("Checksum mismatch; download discarded, retry.");}
    }
    Uri collection(JSONObject f)throws Exception{return f.getString("kind").equals("Video")?MediaStore.Video.Media.EXTERNAL_CONTENT_URI:MediaStore.Images.Media.EXTERNAL_CONTENT_URI;}
    boolean alreadySaved(JSONObject f,String name,String sha)throws Exception{
        if(Build.VERSION.SDK_INT>=29){
            Uri coll=collection(f);ContentResolver cr=context.getContentResolver();
            try(Cursor c=cr.query(coll,new String[]{MediaStore.MediaColumns._ID},MediaStore.MediaColumns.DISPLAY_NAME+"=? AND "+MediaStore.MediaColumns.RELATIVE_PATH+"=? AND "+MediaStore.MediaColumns.IS_PENDING+"=0",new String[]{name,"DCIM/Camera/"},null)){
                if(c!=null&&c.moveToFirst()){Uri u=ContentUris.withAppendedId(coll,c.getLong(0));if(Client.sha(cr.openInputStream(u)).equals(sha))return true;throw new IOException("A different file already has this name");}
            }
        }else{
            File dst=new File(new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DCIM),"Camera"),name);
            if(dst.exists()){if(Client.sha(new FileInputStream(dst)).equals(sha))return true;throw new IOException("A different file already has this name");}
        }
        return false;
    }
    void publish(JSONObject f,File part,String name,String sha)throws Exception{
        if(Build.VERSION.SDK_INT>=29){
            ContentResolver cr=context.getContentResolver();ContentValues v=new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME,name);v.put(MediaStore.MediaColumns.MIME_TYPE,f.getString("mime"));v.put(MediaStore.MediaColumns.RELATIVE_PATH,"DCIM/Camera/");v.put(MediaStore.MediaColumns.IS_PENDING,1);
            Uri u=cr.insert(collection(f),v);if(u==null)throw new IOException("MediaStore could not create file");
            boolean success=false;try{
                try(InputStream in=new FileInputStream(part);OutputStream out=cr.openOutputStream(u,"w")){if(out==null)throw new IOException("MediaStore stream unavailable");copy(in,out);}
                if(!Client.sha(cr.openInputStream(u)).equals(sha))throw new IOException("Saved file checksum mismatch");
                ContentValues done=new ContentValues();done.put(MediaStore.MediaColumns.IS_PENDING,0);
                if(cr.update(u,done,null,null)!=1)throw new IOException("MediaStore publish failed");success=true;
            }finally{if(!success)cr.delete(u,null,null);}
        }else{
            File dir=new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DCIM),"Camera");if(!dir.exists()&&!dir.mkdirs())throw new IOException("Cannot open camera folder");
            File dst=new File(dir,name);if(dst.exists())throw new IOException("Destination already exists");
            File stage=new File(dir,".photobridge-"+sha+".part");
            try{try(InputStream in=new FileInputStream(part);FileOutputStream out=new FileOutputStream(stage)){copy(in,out);out.getFD().sync();}
                if(!Client.sha(new FileInputStream(stage)).equals(sha))throw new IOException("Camera copy checksum mismatch");
                if(dst.exists()||!stage.renameTo(dst))throw new IOException("Cannot publish camera copy");
                MediaScannerConnection.scanFile(context,new String[]{dst.getAbsolutePath()},new String[]{f.getString("mime")},null);
            }finally{if(stage.exists())stage.delete();}
        }
    }
    static void copy(InputStream in,OutputStream out)throws IOException{byte[] b=new byte[256*1024];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
}
