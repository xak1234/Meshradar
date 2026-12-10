package games.franks.meshradar;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Meshradar for Android: a full-screen window onto the Meshradar console.
 * The console address and access key are kept on the phone. The key is handed to the console
 * as the same "mk" cookie its own login page sets, so the page loads straight in.
 */
public class MainActivity extends Activity {
    private static final int BG = Color.rgb(5, 11, 6);
    private static final int GREEN = Color.rgb(146, 252, 98);
    private static final int EDGE = Color.rgb(47, 106, 34);

    private WebView web;
    private SharedPreferences prefs;
    private AlertDialog dialog;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        prefs = getSharedPreferences("meshradar", MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG);

        web = new WebView(this);
        web.setBackgroundColor(BG);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setSupportZoom(false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                String host = Uri.parse(baseUrl()).getHost();
                if (host != null && host.equalsIgnoreCase(u.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u)); // maps and other links open outside
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showError(String.valueOf(err.getDescription()));
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        TextView gear = new TextView(this);
        gear.setText("⚙");
        gear.setTextColor(GREEN);
        gear.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        gear.setGravity(Gravity.CENTER);
        gear.setContentDescription("Meshradar settings");
        GradientDrawable ring = new GradientDrawable();
        ring.setShape(GradientDrawable.OVAL);
        ring.setColor(Color.argb(190, 3, 9, 4));
        ring.setStroke(dp(1), EDGE);
        gear.setBackground(ring);
        gear.setOnClickListener(v -> showSettings(false));
        FrameLayout.LayoutParams gp = new FrameLayout.LayoutParams(dp(38), dp(38), Gravity.TOP | Gravity.END);
        gp.setMargins(0, dp(8), dp(8), 0);
        root.addView(gear, gp);

        setContentView(root);

        if (state != null) {
            web.restoreState(state);
        } else if (!prefs.contains("url")) {
            showSettings(true);
        } else {
            load();
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private String baseUrl() {
        String u = prefs.getString("url", BuildConfig.DEFAULT_URL).trim();
        if (!u.startsWith("http://") && !u.startsWith("https://")) u = "https://" + u;
        return u.endsWith("/") ? u : u + "/";
    }

    private void load() {
        String url = baseUrl();
        String key = prefs.getString("key", "");
        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        if (!key.isEmpty()) {
            cm.setCookie(url, "mk=" + key + "; Path=/" + (url.startsWith("https://") ? "; Secure" : ""));
        }
        cm.flush();
        web.loadUrl(url);
    }

    private TextView label(String text, int top) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setPadding(0, dp(top), 0, 0);
        return t;
    }

    private void showSettings(boolean firstRun) {
        if (dialog != null && dialog.isShowing()) dialog.dismiss();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(22), dp(8), dp(22), 0);

        EditText url = new EditText(this);
        url.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setSingleLine(true);
        url.setText(prefs.getString("url", BuildConfig.DEFAULT_URL));

        EditText key = new EditText(this);
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setSingleLine(true);
        key.setText(prefs.getString("key", ""));

        TextView note = label("The access key is the one in the console's config.json. "
                + "Away from home, your VPN (for example Tailscale) must be connected.", 14);
        note.setAlpha(0.7f);

        box.addView(label("Console address", 0));
        box.addView(url);
        box.addView(label("Access key", 12));
        box.addView(key);
        box.addView(note);

        AlertDialog.Builder b = new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle("Meshradar")
                .setView(box)
                .setPositiveButton("Connect", (d, w) -> {
                    prefs.edit()
                            .putString("url", url.getText().toString().trim())
                            .putString("key", key.getText().toString().trim())
                            .apply();
                    load();
                });
        if (firstRun) {
            b.setCancelable(false);
        } else {
            b.setNegativeButton("Cancel", null).setNeutralButton("Reload", (d, w) -> load());
        }
        dialog = b.show();
    }

    private void showError(String why) {
        if (dialog != null && dialog.isShowing()) return;
        dialog = new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle("Can't reach the console")
                .setMessage(why + "\n\n" + baseUrl()
                        + "\n\nCheck the console is running. Away from home, check your VPN is connected.")
                .setPositiveButton("Retry", (d, w) -> load())
                .setNeutralButton("Settings", (d, w) -> showSettings(false))
                .setNegativeButton("Close", null)
                .show();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
    }

    @Override
    protected void onPause() {
        web.onPause();
        super.onPause();
    }
}
