import 'package:dio/dio.dart';
import 'package:dio_smart_retry/dio_smart_retry.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../auth/secure_store.dart';
import '../config/api_config.dart';

/// Phase 3a contract: every authenticated call carries an
/// `Authorization: Bearer <session_jwt>` header AND every shop-floor
/// capture additionally carries `X-Device-Token: <device_jwt>`. The
/// interceptor pulls both from secure storage and attaches them on the
/// way out, then unwraps the standard `{detail: {error_code,message}}`
/// envelope into a strongly-typed [ApiError] on the way back.
class V2dApi {
  V2dApi({required this.baseUrl, required this.store})
      : dio = Dio(BaseOptions(
          baseUrl: baseUrl,
          connectTimeout: const Duration(seconds: 10),
          receiveTimeout: const Duration(seconds: 30),
          contentType: 'application/json',
        )) {
    dio.interceptors
      ..add(_AuthInterceptor(store))
      ..add(RetryInterceptor(
        dio: dio,
        retries: 2,
        retryDelays: const [Duration(milliseconds: 250), Duration(seconds: 1)],
      ))
      ..add(_ErrorEnvelopeInterceptor());
  }

  final String baseUrl;
  final V2dSecureStore store;
  final Dio dio;

  Future<Map<String, dynamic>> get(String path, {Map<String, dynamic>? query}) async {
    final r = await dio.get<Map<String, dynamic>>(path, queryParameters: query);
    return r.data ?? const {};
  }

  Future<List<dynamic>> getList(String path, {Map<String, dynamic>? query}) async {
    final r = await dio.get<List<dynamic>>(path, queryParameters: query);
    return r.data ?? const [];
  }

  Future<Map<String, dynamic>> post(
    String path, {
    Map<String, dynamic>? body,
    Options? options,
  }) async {
    final r = await dio.post<Map<String, dynamic>>(path, data: body, options: options);
    return r.data ?? const {};
  }
}

class _AuthInterceptor extends Interceptor {
  _AuthInterceptor(this.store);

  final V2dSecureStore store;

  @override
  Future<void> onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final headers = options.headers;
    final session = await store.readSessionToken();
    if (session != null) headers['Authorization'] = 'Bearer $session';

    // Always attach the device token when this handset has one, so every
    // device-bound endpoint (operator-login, /mes/capture, attest, …) is
    // covered and can't silently miss the header. It's harmless on routes
    // that ignore it (same trusted backend that already gets the bearer
    // token). A caller that set ``X-Device-Token`` explicitly wins; the
    // legacy ``X-V2D-Device-Required`` marker is still accepted but no
    // longer required.
    options.headers.remove('X-V2D-Device-Required');
    if (headers['X-Device-Token'] == null) {
      final dev = await store.readDeviceToken();
      if (dev != null) headers['X-Device-Token'] = dev;
    }
    handler.next(options);
  }
}

/// Set by the auth controller. Invoked when the API rejects a request
/// because the operator session expired / is invalid, so the app can
/// transition smoothly to the login screen (only on real expiry).
void Function()? onAuthExpired;

const _authExpiredCodes = {
  "auth.invalid_token",
  "auth.missing_token",
  "auth.token_kind_mismatch",
};

class _ErrorEnvelopeInterceptor extends Interceptor {
  @override
  void onError(DioException err, ErrorInterceptorHandler handler) {
    final res = err.response;
    if (res != null) {
      final detail = res.data is Map ? (res.data as Map)['detail'] : null;
      if (detail is Map && detail['error_code'] is String) {
        final code = detail['error_code'] as String;
        if (res.statusCode == 401 && _authExpiredCodes.contains(code)) {
          onAuthExpired?.call();
        }
        handler.next(
          DioException(
            requestOptions: err.requestOptions,
            response: res,
            type: err.type,
            error: ApiError(
              status: res.statusCode ?? -1,
              errorCode: code,
              message: (detail['message'] as String?) ?? 'Request failed',
            ),
          ),
        );
        return;
      }
    }
    handler.next(err);
  }
}

/// Stable error envelope. Mobile maps `errorCode` → localized copy via
/// the i18n bundle (`assets/l10n/{locale}.arb`); never display the
/// raw English `message` to operators.
class ApiError implements Exception {
  ApiError({required this.status, required this.errorCode, required this.message});

  final int status;
  final String errorCode;
  final String message;

  @override
  String toString() => 'ApiError($status, $errorCode): $message';
}

/// Builds the API client against the *runtime* base URL
/// ([apiBaseUrlProvider]) — hydrated from secure storage at startup and
/// mutable via the Settings screen / pairing QR. Watching the provider
/// means changing the URL transparently rebuilds the Dio client (and,
/// transitively, anything that depends on this provider).
final v2dApiProvider = Provider<V2dApi>((ref) {
  final baseUrl = ref.watch(apiBaseUrlProvider);
  final store = ref.watch(v2dSecureStoreProvider);
  return V2dApi(baseUrl: baseUrl, store: store);
});
