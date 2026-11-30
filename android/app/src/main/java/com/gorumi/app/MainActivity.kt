package com.gorumi.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.gorumi.app.ui.AppEvent
import com.gorumi.app.ui.AppTab
import com.gorumi.app.ui.GorumiApp
import com.gorumi.app.ui.GorumiTheme
import com.gorumi.app.ui.ProductEvent
import com.gorumi.app.ui.ProductRoute
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
        )
        setContent {
            val model: GorumiViewModel = viewModel()
            val state by model.ui.collectAsStateWithLifecycle()
            val product by model.product.collectAsStateWithLifecycle()
            val connection by model.connection.collectAsStateWithLifecycle()
            val scope = rememberCoroutineScope()
            DisposableEffect(model, lifecycle) {
                val observer = LifecycleEventObserver { _, event ->
                    when (event) {
                        Lifecycle.Event.ON_START -> model.onForeground(true)
                        Lifecycle.Event.ON_STOP -> model.onForeground(false)
                        else -> Unit
                    }
                }
                lifecycle.addObserver(observer)
                model.onForeground(lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED))
                onDispose { lifecycle.removeObserver(observer); model.onForeground(false) }
            }
            val handleSubRouteBack = !connection.visible && product.route in setOf(
                ProductRoute.DAILY_LIST,
                ProductRoute.DAILY_DETAIL,
                ProductRoute.DAILY_HISTORY,
                ProductRoute.INITIAL_QUESTIONS,
                ProductRoute.TASTES,
                ProductRoute.ACCOUNT,
            )
            val handleTabBack = !connection.visible && product.route == ProductRoute.MAIN && state.tab != AppTab.HOME
            BackHandler(enabled = handleSubRouteBack || handleTabBack) {
                if (handleSubRouteBack) model.onProductEvent(ProductEvent.Back)
                else model.onEvent(AppEvent.SelectTab(AppTab.HOME))
            }
            val handleProductEvent: (ProductEvent) -> Unit = { event ->
                when (event) {
                    is ProductEvent.OAuth -> scope.launch {
                        model.oauth(
                            event = event,
                            tokenProvider = { nonce ->
                                OAuthBridge.token(
                                    activity = this@MainActivity,
                                    provider = event.provider,
                                    nonce = nonce,
                                    reauthenticate = event.action != "login",
                                )
                            },
                            onDeleted = { OAuthBridge.clear(this@MainActivity) },
                        )
                    }
                    ProductEvent.Logout -> scope.launch {
                        model.logout { OAuthBridge.clear(this@MainActivity) }
                    }
                    else -> model.onProductEvent(event)
                }
            }
            GorumiApp(state, model::onEvent, product, handleProductEvent)
            if (connection.visible && BuildConfig.DEBUG) {
                GorumiTheme { ConnectionDialog(connection, model::saveConnection, model::dismissSettings) }
            }
        }
    }
}

@Composable
private fun ConnectionDialog(state: ConnectionUiState, onSave: (String, String) -> Unit, onDismiss: () -> Unit) {
    var url by remember { mutableStateOf(state.current?.baseUrl ?: "http://10.0.2.2:18080/") }
    var token by remember { mutableStateOf(state.current?.token.orEmpty()) }
    AlertDialog(
        modifier = Modifier.imePadding().testTag("connection_dialog"),
        onDismissRequest = onDismiss,
        title = { Text("로컬 서버 연결") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("개발 빌드용 설정이에요. 서버 주소와 개발 토큰을 입력해 주세요.")
                OutlinedTextField(url, { url = it }, label = { Text("서버 주소") }, singleLine = true, enabled = !state.saving, modifier = Modifier.fillMaxWidth().testTag("server_url"))
                OutlinedTextField(token, { token = it }, label = { Text("개발 토큰") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), enabled = !state.saving, modifier = Modifier.fillMaxWidth().testTag("server_token"))
                Text("연결을 바꾸면 해당 서버·토큰으로 만든 대화 목록을 불러와요.", style = MaterialTheme.typography.bodySmall)
                state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = { TextButton(enabled = !state.saving, onClick = { onSave(url, token) }, modifier = Modifier.testTag("save_connection")) { Text(if (state.saving) "저장 중" else "연결 저장") } },
        dismissButton = { TextButton(enabled = !state.saving, onClick = onDismiss) { Text("닫기") } },
    )
}
