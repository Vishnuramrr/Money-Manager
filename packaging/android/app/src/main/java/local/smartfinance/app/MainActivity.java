package local.smartfinance.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.util.Base64;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;
import android.widget.Toast;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import org.json.JSONObject;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Locale;
import java.util.Set;

public class MainActivity extends Activity {
    private WebView web;
    private String baseUrl, token;
    private SpeechRecognizer recognizer;
    private TextToSpeech tts;
    private boolean ttsReady, recording, awaitingPermission, captureRequested;
    private String speakingId, finalUtterance;
    private byte[] pendingExport;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable recordingTimeout = () -> stopCapture();

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView loading = new TextView(this);
        loading.setText("Smart Finance AI\n\nStarting your private phone ledger…");
        loading.setTextSize(22); loading.setPadding(30,70,30,30);
        setContentView(loading);
        tts = new TextToSpeech(getApplicationContext(), result -> ttsReady = result == TextToSpeech.SUCCESS);
        new Thread(() -> {
            try {
                File webFiles = new File(getFilesDir(), "web");
                copyAsset("web", webFiles);
                synchronized (MainActivity.class) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                }
                String result = Python.getInstance().getModule("mobile_backend").callAttr("start", new File(getFilesDir(), "ledger").getPath(), webFiles.getPath()).toString();
                JSONObject setup = new JSONObject(result);
                baseUrl = setup.getString("url"); token = setup.getString("token");
                runOnUiThread(this::showApp);
            } catch (Exception error) {
                android.util.Log.e("SmartFinance", "Android startup failed", error);
                runOnUiThread(() -> new AlertDialog.Builder(this).setTitle("Smart Finance could not start")
                    .setMessage("The private phone app could not start. No existing ledger is replaced.\n\n" + error.getClass().getSimpleName())
                    .setPositiveButton("Close", (dialog, which) -> finish()).show());
            }
        }, "SmartFinanceStartup").start();
    }

    private void copyAsset(String source, File destination) throws Exception {
        String[] children = getAssets().list(source);
        if (children != null && children.length > 0) {
            if (!destination.isDirectory() && !destination.mkdirs()) throw new Exception("Asset directory unavailable");
            for (String child : children) copyAsset(source + "/" + child, new File(destination, child));
        } else {
            try (InputStream input = getAssets().open(source); OutputStream output = new FileOutputStream(destination)) {
                byte[] buffer = new byte[16384]; int count;
                while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
            }
        }
    }

    private boolean local(Uri uri) {
        Uri base = Uri.parse(baseUrl);
        return "http".equals(uri.getScheme()) && "127.0.0.1".equals(uri.getHost()) && uri.getPort() == base.getPort();
    }

    private void showApp() {
        if (isFinishing() || isDestroyed()) return;
        WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true); settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false); settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportMultipleWindows(false); settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true); settings.setTextZoom(100);
        web.addJavascriptInterface(new NativeBridge(), "SmartFinanceNative");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) { return !local(request.getUrl()); }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                String scheme = request.getUrl().getScheme();
                if (local(request.getUrl()) || "blob".equals(scheme) || "data".equals(scheme)) return null;
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Offline only", java.util.Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onPageFinished(WebView view, String url) {
                if (!local(Uri.parse(url))) return;
                view.evaluateJavascript("(()=>{if(window.__sfDownloads)return;window.__sfDownloads=true;const original=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){if(this.download&&this.href.startsWith('blob:')){const name=this.download;fetch(this.href).then(r=>r.blob()).then(blob=>{const reader=new FileReader();reader.onload=()=>SmartFinanceNative.saveFile(reader.result.split(',')[1],name);reader.readAsDataURL(blob);});}else original.call(this);};})()", null);
            }
        });
        android.widget.FrameLayout container = new android.widget.FrameLayout(this);
        container.addView(web, new android.widget.FrameLayout.LayoutParams(-1, -1));
        setContentView(container);
        container.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.ime());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        web.loadUrl(baseUrl + "#dashboard");
        if (!getPreferences(MODE_PRIVATE).getBoolean("offlinePreviewNotice", false)) {
            new AlertDialog.Builder(this).setTitle("Standalone Android preview")
                .setMessage("This app keeps a separate ledger on this phone. Ledger questions work offline. The desktop general-knowledge model is not included. Voice uses installed Android offline speech packs and tone profiles.")
                .setPositiveButton("Continue", (dialog, which) -> getPreferences(MODE_PRIVATE).edit().putBoolean("offlinePreviewNotice", true).apply()).show();
        }
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String utterance) { if (speakingId != null) emit("speaking", "", speakingId); }
            @Override public void onDone(String utterance) {
                if (utterance != null && utterance.equals(finalUtterance)) { String id = speakingId; speakingId = null; emit("spoken", "", id); }
            }
            @Override public void onError(String utterance) { String id = speakingId; speakingId = null; emit("playback-error", "The installed offline voice could not speak this reply.", id); }
        });
    }

    private void emit(String type, String text, String id) {
        try {
            JSONObject detail = new JSONObject(); detail.put("type", type); detail.put("text", text); detail.put("id", id == null ? JSONObject.NULL : id);
            String script = "window.dispatchEvent(new CustomEvent('smartfinance-voice',{detail:" + detail + "}));";
            runOnUiThread(() -> { if (web != null && !isDestroyed()) web.evaluateJavascript(script, null); });
        } catch (Exception ignored) {}
    }

    private void startCapture() {
        if (!captureRequested) return;
        stopSpeaking();
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            awaitingPermission = true;
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 41); return;
        }
        if (!SpeechRecognizer.isOnDeviceRecognitionAvailable(this)) {
            emit("capture-error", "Offline speech recognition is unavailable. Install an offline English speech pack in Android voice settings; typed chat still works.", null); return;
        }
        cancelCapture(false);
        captureRequested = true;
        recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(this);
        final SpeechRecognizer current = recognizer;
        recognizer.setRecognitionListener(new RecognitionListener() {
            public void onReadyForSpeech(Bundle params) { if (recognizer != current) return; recording = true; emit("recording", "", null); }
            public void onBeginningOfSpeech() {}
            public void onRmsChanged(float value) {}
            public void onBufferReceived(byte[] buffer) {}
            public void onEndOfSpeech() { if (recognizer != current) return; recording = false; handler.removeCallbacks(recordingTimeout); emit("processing", "", null); }
            public void onError(int code) {
                if (recognizer != current) return;
                cancelCapture(false);
                emit("capture-error", code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT ? "No speech was recognized. Tap the microphone and try again." : "Offline speech could not finish (" + code + "). Check the installed English speech pack.", null);
            }
            public void onResults(Bundle results) {
                if (recognizer != current) return;
                ArrayList<String> words = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                cancelCapture(false);
                if (words == null || words.isEmpty() || words.get(0).trim().isEmpty()) emit("capture-error", "No speech was recognized. Please try again.", null);
                else emit("transcript", words.get(0).trim(), null);
            }
            public void onPartialResults(Bundle results) {}
            public void onEvent(int type, Bundle params) {}
        });
        Intent input = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        input.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        input.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-US");
        input.putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true);
        input.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1);
        recognizer.startListening(input);
        recording = true;
        handler.postDelayed(recordingTimeout, 30000);
    }
    private void stopCapture() {
        if (awaitingPermission) { cancelCapture(true); return; }
        handler.removeCallbacks(recordingTimeout);
        if (recognizer != null && recording) { recording = false; recognizer.stopListening(); emit("processing", "", null); }
    }
    private void cancelCapture(boolean notify) {
        handler.removeCallbacks(recordingTimeout); recording = false; captureRequested = false; awaitingPermission = false;
        if (recognizer != null) { recognizer.cancel(); recognizer.destroy(); recognizer = null; }
        if (notify) emit("cancelled", "", null);
    }
    private void stopSpeaking() {
        String id = speakingId; speakingId = null; finalUtterance = null;
        if (tts != null) tts.stop();
        if (id != null) emit("spoken", "", id);
    }
    private void speak(String id, String text, String profile) {
        cancelCapture(false); stopSpeaking();
        if (!ttsReady) { emit("playback-error", "The Android text-to-speech engine is not ready.", id); return; }
        Voice chosen = null;
        Set<Voice> voices = tts.getVoices();
        if (voices != null) for (Voice voice : voices) {
            if (!voice.isNetworkConnectionRequired() && !voice.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED) && voice.getLocale().getLanguage().equals("en") && (chosen == null || voice.getQuality() > chosen.getQuality())) chosen = voice;
        }
        if (chosen == null || tts.setVoice(chosen) != TextToSpeech.SUCCESS) {
            emit("playback-error", "Install an offline English voice in Android text-to-speech settings.", id); return;
        }
        // Android does not provide a gender field. These are pitch profiles of the installed offline voice.
        tts.setPitch("male".equals(profile) ? 0.85f : 1.05f); tts.setSpeechRate(0.9f);
        speakingId = id;
        int limit = Math.min(TextToSpeech.getMaxSpeechInputLength(), 3500);
        int count = (text.length() + limit - 1) / limit;
        finalUtterance = id + ":" + (count - 1);
        for (int start = 0, index = 0; start < text.length(); start += limit, index++) {
            int end = Math.min(text.length(), start + limit);
            int code = tts.speak(text.substring(start, end), index == 0 ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD, null, id + ":" + index);
            if (code == TextToSpeech.ERROR) { stopSpeaking(); emit("playback-error", "The offline voice could not speak this reply.", id); break; }
        }
    }

    public class NativeBridge {
        @JavascriptInterface public String getApiBase() { return baseUrl + "api"; }
        @JavascriptInterface public String getSessionToken() { return token; }
        @JavascriptInterface public void startCapture() { runOnUiThread(() -> { captureRequested = true; MainActivity.this.startCapture(); }); }
        @JavascriptInterface public void stopCapture() { runOnUiThread(() -> MainActivity.this.stopCapture()); }
        @JavascriptInterface public void cancelCapture() { runOnUiThread(() -> MainActivity.this.cancelCapture(true)); }
        @JavascriptInterface public void speak(String id, String text, String profile) {
            if (id == null || text == null || text.length() > 16000 || text.trim().isEmpty()) return;
            runOnUiThread(() -> MainActivity.this.speak(id, text, profile));
        }
        @JavascriptInterface public void stopSpeaking() { runOnUiThread(() -> MainActivity.this.stopSpeaking()); }
        @JavascriptInterface public void saveFile(String encoded, String name) {
            if (encoded == null || encoded.length() > 16000000 || name == null) return;
            try {
                byte[] data = Base64.decode(encoded, Base64.DEFAULT);
                String safeName = name.replaceAll("[\\\\/\\r\\n]", "_");
                if (!safeName.endsWith(".csv")) return;
                runOnUiThread(() -> {
                    if (pendingExport != null) return;
                    pendingExport = data;
                    Intent create = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("text/csv").putExtra(Intent.EXTRA_TITLE, safeName);
                    startActivityForResult(create, 42);
                });
            } catch (IllegalArgumentException ignored) {}
        }
    }
    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code == 41) {
            awaitingPermission = false;
            if (!captureRequested) return;
            if (grants.length > 0 && grants[0] == PackageManager.PERMISSION_GRANTED) startCapture();
            else { captureRequested = false; emit("capture-error", "Microphone permission was denied. Typed chat still works.", null); }
        }
    }
    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == 42) {
            byte[] content = pendingExport; pendingExport = null;
            if (result == RESULT_OK && data != null && data.getData() != null && content != null) {
                try (OutputStream out = getContentResolver().openOutputStream(data.getData())) {
                    if (out == null) throw new Exception("Output unavailable");
                    out.write(content); Toast.makeText(this,"CSV saved",Toast.LENGTH_SHORT).show();
                } catch (Exception error) { Toast.makeText(this,"The CSV could not be saved",Toast.LENGTH_LONG).show(); }
            }
        }
    }
    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
    @Override protected void onPause() { super.onPause(); if (!awaitingPermission) cancelCapture(true); stopSpeaking(); }
    @Override protected void onStop() { super.onStop(); cancelCapture(true); }
    @Override protected void onDestroy() {
        cancelCapture(false); stopSpeaking();
        if (tts != null) tts.shutdown();
        if (web != null) { web.removeJavascriptInterface("SmartFinanceNative"); web.destroy(); web = null; }
        super.onDestroy();
    }
}
