package com.photobridge.gateway;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import org.json.JSONObject;
import org.json.JSONArray;
import java.net.URL;
import java.net.HttpURLConnection;
import java.io.*;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;
import java.util.UUID;
import java.util.regex.Pattern;

final class Client {
    final SharedPreferences prefs;
    Client(Context c){prefs=c.getSharedPreferences("gateway",Context.MODE_PRIVATE);}
    static String hex(byte[] v){StringBuilder b=new StringBuilder();for(byte x:v)b.append(String.format(java.util.Locale.US,"%02x",x&255));return b.toString();}
    static String sha(InputStream in) throws Exception {MessageDigest d=MessageDigest.getInstance("SHA-256");byte[] b=new byte[1024*1024];int n;try(InputStream s=in){while((n=s.read(b))!=-1)d.update(b,0,n);}return hex(d.digest());}
    static boolean lan(String h){
        if(!h.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}"))return false;
        String[] a=h.split("\\.");int[] x=new int[4];for(int i=0;i<4;i++){x[i]=Integer.parseInt(a[i]);if(x[i]>255)return false;}
        return x[0]==10||x[0]==192&&x[1]==168||x[0]==172&&x[1]>=16&&x[1]<=31||x[0]==169&&x[1]==254;
    }
    static URL base(String s)throws Exception {URL u=new URL(s);if(!"https".equals(u.getProtocol())||!lan(u.getHost())||u.getPort()<1||u.getPort()>65535||u.getUserInfo()!=null||u.getQuery()!=null||u.getRef()!=null||!(u.getPath().isEmpty()||u.getPath().equals("/")))throw new IOException("The code does not hold a home network address");return u;}
    boolean paired(){return prefs.contains("token");}
    String server(){return prefs.getString("server","");}
    void forget(){prefs.edit().remove("server").remove("pin").remove("token").apply();}
    String id(){String id=prefs.getString("device_id",null);if(id==null){id=UUID.randomUUID().toString();prefs.edit().putString("device_id",id).commit();}return id;}
    HttpsURLConnection connect(String origin,String pin,String path,String token)throws Exception{
        URL server=base(origin);if(!pin.matches("[0-9a-f]{64}")||!path.startsWith("/v1/"))throw new IOException("Invalid connection configuration");
        X509TrustManager trust=new X509TrustManager(){
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] chain,String auth)throws java.security.cert.CertificateException{throw new java.security.cert.CertificateException("Client certificates unsupported");}
            public void checkServerTrusted(X509Certificate[] chain,String auth)throws java.security.cert.CertificateException{
                try {if(chain==null||chain.length==0)throw new Exception("No certificate");chain[0].checkValidity();String got=hex(MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded()));if(!MessageDigest.isEqual(pin.getBytes("US-ASCII"),got.getBytes("US-ASCII")))throw new Exception("Fingerprint mismatch");}
                catch(Exception e){throw new java.security.cert.CertificateException("Server certificate does not match the QR code",e);}
            }};
        SSLContext ssl=SSLContext.getInstance("TLS");ssl.init(null,new TrustManager[]{trust},null);
        HttpsURLConnection c=(HttpsURLConnection)new URL("https",server.getHost(),server.getPort(),path).openConnection();
        c.setSSLSocketFactory(ssl.getSocketFactory());c.setHostnameVerifier((host,session)->host.equals(server.getHost()));c.setConnectTimeout(10000);c.setReadTimeout(45000);c.setInstanceFollowRedirects(false);
        if(token!=null)c.setRequestProperty("Authorization","Bearer "+token);
        return c;
    }
    JSONObject json(HttpsURLConnection c,JSONObject body)throws Exception{
        try{
            if(body!=null){byte[] data=body.toString().getBytes("UTF-8");c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");c.setFixedLengthStreamingMode(data.length);try(OutputStream out=c.getOutputStream()){out.write(data);}}
            int status=c.getResponseCode();InputStream in=status>=200&&status<300?c.getInputStream():c.getErrorStream();String text=read(in,2*1024*1024);
            if(status!=200){String e="Server returned "+status;try{e=new JSONObject(text).optString("error",e);}catch(Exception ignored){}throw new IOException(e);}
            return new JSONObject(text);
        }finally{c.disconnect();}
    }
    static String read(InputStream in,int max)throws IOException{if(in==null)return "";try(InputStream s=in;ByteArrayOutputStream b=new ByteArrayOutputStream()){byte[] a=new byte[8192];int n;while((n=s.read(a))!=-1){if(b.size()+n>max)throw new IOException("Response too large");b.write(a,0,n);}return b.toString("UTF-8");}}
    void pair(String code)throws Exception{
        String[] p=code.trim().split("\\|",-1);if(p.length!=4||!p[0].equals("PB1")||!p[2].matches("[0-9a-f]{64}")||!p[3].matches("[A-Za-z0-9_-]{40,64}"))throw new IOException("That is not a Sandook pairing code for a Pixel. On the PC, open Devices, then Pair Pixel.");
        base(p[1]);JSONObject data=new JSONObject().put("device_id",id()).put("name",Build.MODEL).put("code",p[3]);
        JSONObject r=json(connect(p[1],p[2],"/v1/pair",null),data);String token=r.getString("token");if(!token.matches("[A-Za-z0-9_-]{40,64}"))throw new IOException("Invalid pairing response");
        prefs.edit().putString("server",p[1]).putString("pin",p[2]).putString("token",token).commit();
    }
    HttpsURLConnection request(String path)throws Exception{if(!paired())throw new IOException("Pair this Pixel with your PC first");return connect(server(),prefs.getString("pin",""),path,prefs.getString("token",""));}
    // "charging" is optional: a PC older than 0.8 ignores it.
    JSONObject heartbeat(long free,int battery,boolean charging)throws Exception{return json(request("/v1/heartbeat"),new JSONObject().put("free_bytes",free).put("battery",battery).put("charging",charging));}
    JSONArray manifest()throws Exception{return json(request("/v1/manifest"),null).getJSONArray("files");}
    void receipt(String sha,long size)throws Exception{JSONObject r=json(request("/v1/receipt"),new JSONObject().put("sha",sha).put("size",size));if(!r.optBoolean("received"))throw new IOException("Receipt rejected");}
}
