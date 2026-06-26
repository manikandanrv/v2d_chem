// Phase MMI-MOBILE — local outbox for scan actions.
//
// Buffers receive / issue / count actions captured while offline
// (or while online — they all go through here for a uniform
// idempotency contract). When connectivity returns, drains via
// the batch endpoint so a flaky 4G connection doesn't waste a
// round-trip per row.

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite/sqflite.dart';

import 'scan_api.dart';

class ScanOutbox {
  ScanOutbox(this.api);
  final ScanApi api;
  Database? _db;
  StreamSubscription<List<ConnectivityResult>>? _sub;
  bool _draining = false;
  final _drained = StreamController<int>.broadcast();

  Stream<int> get onDrained => _drained.stream;

  Future<Database> _open() async {
    if (_db != null) return _db!;
    final dir = await getApplicationSupportDirectory();
    final path = p.join(dir.path, 'v2d_scan_outbox.db');
    _db = await openDatabase(path, version: 1, onCreate: (db, _) async {
      await db.execute('''
        CREATE TABLE outbox (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          idempotency_key TEXT NOT NULL,
          action TEXT NOT NULL,
          parameters TEXT NOT NULL,
          captured_at INTEGER NOT NULL
        )
      ''');
    });
    return _db!;
  }

  Future<void> start() async {
    await _open();
    _sub ??= Connectivity().onConnectivityChanged.listen((_) => unawaited(drain()));
    unawaited(drain());
  }

  Future<void> stop() async {
    await _sub?.cancel();
    _sub = null;
  }

  /// Generates a short random key. 12 chars × 36-alphabet ≈
  /// 4.7e18 — safe against same-tenant collisions.
  String makeKey() {
    const a = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    final r = Random.secure();
    return List.generate(12, (_) => a[r.nextInt(a.length)]).join();
  }

  /// Append an action. Called by every tab on submit; the drain
  /// loop pushes them server-side as soon as connectivity is up.
  Future<int> enqueue({
    required String action,
    required Map<String, dynamic> parameters,
    String? idempotencyKey,
  }) async {
    final key = idempotencyKey ?? makeKey();
    final db = await _open();
    final id = await db.insert('outbox', {
      'idempotency_key': key,
      'action': action,
      'parameters': jsonEncode(parameters),
      'captured_at': DateTime.now().millisecondsSinceEpoch,
    });
    unawaited(drain());
    return id;
  }

  Future<int> pendingCount() async {
    final db = await _open();
    final r = await db.rawQuery('SELECT COUNT(*) AS n FROM outbox');
    return Sqflite.firstIntValue(r) ?? 0;
  }

  Future<void> drain() async {
    if (_draining) return;
    _draining = true;
    try {
      final db = await _open();
      while (true) {
        final rows = await db.query('outbox', orderBy: 'id ASC', limit: 20);
        if (rows.isEmpty) break;
        final items = rows.map((r) => {
          'idempotency_key': r['idempotency_key'] as String,
          'action': r['action'] as String,
          'parameters': jsonDecode(r['parameters'] as String),
        }).toList();
        try {
          final results = await api.drainBatch(items);
          // Server responded — drop every row from this batch
          // regardless of per-item outcome. The server cached
          // the response (including 4xx) so a future replay
          // returns the same shape; we don't want to retry
          // 4xx forever from the queue.
          for (final row in rows) {
            await db.delete('outbox', where: 'id = ?', whereArgs: [row['id']]);
          }
          _drained.add(results.length);
        } catch (_) {
          // Network error — bail out, retry on next tick.
          return;
        }
      }
    } finally {
      _draining = false;
    }
  }
}

final scanOutboxProvider = Provider<ScanOutbox>((ref) {
  final api = ref.watch(scanApiProvider);
  final ob = ScanOutbox(api);
  unawaited(ob.start());
  ref.onDispose(() => unawaited(ob.stop()));
  return ob;
});
