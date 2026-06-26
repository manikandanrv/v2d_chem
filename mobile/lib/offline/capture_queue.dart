import 'dart:async';
import 'dart:convert';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite/sqflite.dart';

import '../api/v2d_api.dart';

/// Local sqflite-backed queue of capture posts that couldn't reach the
/// server. We retry on every connectivity change + every app
/// foreground. Each row = one POST; once the server accepts it
/// (returns 2xx), the row is deleted.
///
/// We deliberately keep this dumb — no exponential back-off, no
/// per-row retry counter. Shop-floor connectivity flaps in seconds
/// of dead time, not minutes; the next online tick drains everything.
class CaptureQueue {
  CaptureQueue({required this.api});

  final V2dApi api;
  Database? _db;
  StreamSubscription<List<ConnectivityResult>>? _sub;
  bool _draining = false;

  Future<Database> _open() async {
    if (_db != null) return _db!;
    final dir = await getApplicationSupportDirectory();
    final path = p.join(dir.path, 'v2d_capture_queue.db');
    _db = await openDatabase(path, version: 1, onCreate: (db, _) async {
      await db.execute('''
        CREATE TABLE pending (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          path TEXT NOT NULL,
          body TEXT NOT NULL,
          captured_at INTEGER NOT NULL
        )
      ''');
    });
    return _db!;
  }

  Future<void> start() async {
    await _open();
    _sub ??= Connectivity().onConnectivityChanged.listen((_) => unawaited(_drain()));
    unawaited(_drain());
  }

  Future<void> stop() async {
    await _sub?.cancel();
    _sub = null;
  }

  /// Try the POST in-line; if it fails for non-API reasons (offline /
  /// timeout) save the body for the drain loop to retry.
  Future<bool> postOrEnqueue(String path, Map<String, dynamic> body) async {
    try {
      await api.post(path, body: body);
      return true;
    } catch (e) {
      // Persist for retry. We don't differentiate "real" 4xx errors
      // from transport here — Phase 3c+ wires that distinction. For
      // now any failure becomes a queued post; the drain loop will
      // surface persistent 4xx via the UI when the user revisits.
      final db = await _open();
      await db.insert('pending', {
        'path': path,
        'body': jsonEncode(body),
        'captured_at': DateTime.now().millisecondsSinceEpoch,
      });
      return false;
    }
  }

  Future<int> pendingCount() async {
    final db = await _open();
    final r = await db.rawQuery('SELECT COUNT(*) AS n FROM pending');
    return Sqflite.firstIntValue(r) ?? 0;
  }

  Future<void> _drain() async {
    if (_draining) return;
    _draining = true;
    try {
      final db = await _open();
      while (true) {
        final rows = await db.query('pending', orderBy: 'id ASC', limit: 10);
        if (rows.isEmpty) break;
        for (final row in rows) {
          try {
            final body = jsonDecode(row['body'] as String) as Map<String, dynamic>;
            await api.post(row['path'] as String, body: body);
            await db.delete('pending', where: 'id = ?', whereArgs: [row['id']]);
          } catch (_) {
            // Still offline / still failing — bail out, retry on next
            // connectivity tick.
            return;
          }
        }
      }
    } finally {
      _draining = false;
    }
  }
}

final captureQueueProvider = Provider<CaptureQueue>((ref) {
  final api = ref.watch(v2dApiProvider);
  final queue = CaptureQueue(api: api);
  unawaited(queue.start());
  ref.onDispose(() => unawaited(queue.stop()));
  return queue;
});
