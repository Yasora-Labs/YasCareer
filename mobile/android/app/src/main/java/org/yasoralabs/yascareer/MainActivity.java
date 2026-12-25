package org.yasoralabs.yascareer;

import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import androidx.activity.EdgeToEdge;
import androidx.activity.SystemBarStyle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(
            this,
            SystemBarStyle.dark(Color.TRANSPARENT),
            SystemBarStyle.dark(Color.TRANSPARENT)
        );
        // Android 17+ blocks LAN access (YasCareer server) until this runtime permission is granted.
        if (Build.VERSION.SDK_INT >= 37) {
            requestPermissions(new String[] {"android.permission.ACCESS_LOCAL_NETWORK"}, 1);
        }
    }
}
