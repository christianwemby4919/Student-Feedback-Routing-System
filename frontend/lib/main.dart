import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';

@JS('project27Request')
external JSPromise<JSString> sendRequest(
  JSString path,
  JSString method,
  JSString token,
  JSString body,
);

const navy = Color(0xff10233f);
const blue = Color(0xff164e8d);
const teal = Color(0xff096a62);
const background = Color(0xfff0f4f9);
const muted = Color(0xff535f72);
const categories = ['Academic', 'Facilities', 'Services'];
const statuses = {
  'routed': 'Routed',
  'acknowledged': 'Acknowledged',
  'responded': 'Responded',
  'closed': 'Closed',
  'pending': 'Pending',
  'delivered': 'Delivered',
  'manual_review': 'Manual review',
  'manual_resolved': 'Manually resolved',
};

typedef Data = Map<String, dynamic>;

class ApiFailure implements Exception {
  const ApiFailure(this.status, this.message);
  final int status;
  final String message;
}

class Api {
  String token = '';
  Future<dynamic> call(String path, {String method = 'GET', Data? body}) async {
    final result = await sendRequest(
      path.toJS,
      method.toJS,
      token.toJS,
      (body == null ? '' : jsonEncode(body)).toJS,
    ).toDart;
    final reply = jsonDecode(result.toDart) as Data;
    final status = reply['status'] as int;
    final data = reply['data'];
    if (status < 200 || status >= 300) {
      throw ApiFailure(status, (data as Data)['error'] as String);
    }
    return data;
  }
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  SemanticsBinding.instance.ensureSemantics();
  runApp(const FeedbackApp());
}

class FeedbackApp extends StatelessWidget {
  const FeedbackApp({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'Campus Feedback | Christian De vera',
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(seedColor: blue, primary: blue),
        scaffoldBackgroundColor: background,
        textTheme: const TextTheme(
          headlineMedium: TextStyle(fontWeight: FontWeight.w800, color: navy),
          titleLarge: TextStyle(fontWeight: FontWeight.w800, color: navy),
          titleMedium: TextStyle(fontWeight: FontWeight.w700, color: navy),
          bodyMedium: TextStyle(color: navy, height: 1.36),
        ),
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: const Color(0xfff7f9fc),
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: const BorderSide(color: Color(0xffced8e5)),
          ),
        ),
      ),
      home: const Portal(),
    );
  }
}

class Portal extends StatefulWidget {
  const Portal({super.key});
  @override
  State<Portal> createState() => _PortalState();
}

class _PortalState extends State<Portal> {
  final api = Api();
  final loginForm = GlobalKey<FormState>();
  final submitForm = GlobalKey<FormState>();
  final username = TextEditingController();
  final password = TextEditingController();
  final feedback = TextEditingController();
  Data? user;
  List<Data> records = [];
  List<Data> audit = [];
  Data summary = {};
  bool busy = false;
  String error = '';
  String notice = '';
  String category = categories.first;
  String mode = 'normal';
  int view = 0;
  Timer? refreshTimer;
  bool refreshing = false;
  int loadVersion = 0;

  @override
  void initState() {
    super.initState();
    refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      unawaited(refresh());
    });
  }

  Future<void> refresh() async {
    if (!mounted || user == null || busy || refreshing) return;
    refreshing = true;
    final token = api.token;
    try {
      await load();
      if (mounted && api.token == token) setState(() {});
    } on ApiFailure catch (problem) {
      if (mounted && api.token == token) {
        setState(() {
          if (problem.status == 401) clearSession();
          error = problem.message;
        });
      }
    } finally {
      refreshing = false;
    }
  }

  bool get student => user?['role'] == 'student';
  bool get admin => user?['role'] == 'admin';
  bool get canUpdate => admin || user?['role'] == 'coordinator';
  String get roleTitle => switch (user?['role']) {
        'student' => 'Student',
        'coordinator' => 'Office coordinator',
        'reviewer' => 'Reviewer',
        'admin' => 'Administrator',
        _ => '',
      };

  @override
  void dispose() {
    refreshTimer?.cancel();
    username.dispose();
    password.dispose();
    feedback.dispose();
    super.dispose();
  }

  void clearSession() {
    api.token = '';
    user = null;
    view = 0;
    records = [];
    audit = [];
    summary = {};
    feedback.clear();
    mode = 'normal';
    category = categories.first;
  }

  Future<void> task(Future<void> Function() action) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = '';
      notice = '';
    });
    try {
      await action();
    } on ApiFailure catch (problem) {
      if (problem.status == 401 && user != null) clearSession();
      error = problem.message;
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> load() async {
    final version = ++loadVersion;
    final token = api.token;
    final includeAudit = admin;
    final responses = await Future.wait<dynamic>([
      api.call('/feedback'),
      api.call('/summary'),
      if (includeAudit) api.call('/logs'),
    ]);
    // An old request must not populate a different account's dashboard.
    if (!mounted || token != api.token || version != loadVersion) return;
    records = (responses[0] as List).cast<Data>();
    summary = responses[1] as Data;
    audit = includeAudit ? (responses[2] as List).cast<Data>() : [];
  }

  Future<void> signIn() async {
    if (!loginForm.currentState!.validate()) return;
    await task(() async {
      final account = await api.call('/login', method: 'POST', body: {
        'username': username.text.trim(),
        'password': password.text,
      }) as Data;
      password.clear();
      api.token = account['token'] as String;
      user = account;
      await load();
    });
  }

  Future<void> signOut() async {
    await task(() async {
      try {
        await api.call('/logout', method: 'POST');
      } finally {
        clearSession();
      }
    });
  }

  Future<void> submit() async {
    if (!submitForm.currentState!.validate()) return;
    await task(() async {
      final created = await api.call('/feedback', method: 'POST', body: {
        'category': category,
        'message': feedback.text,
        'mode': mode,
      }) as Data;
      feedback.clear();
      mode = 'normal';
      view = 0;
      notice = '${caseLabel(created['id'])} routed to ${created['office']}.';
      await load();
    });
  }

  String caseLabel(dynamic id) => 'FB-${id.toString().padLeft(4, '0')}';
  String timeLabel(dynamic seconds) {
    final date = DateTime.fromMillisecondsSinceEpoch(
        ((seconds as num) * 1000).round(),
        isUtc: true);
    return '${date.toIso8601String().substring(0, 16).replaceFirst('T', ' ')} UTC';
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 870;
    return Scaffold(
      appBar: AppBar(
        backgroundColor: navy,
        foregroundColor: Colors.white,
        toolbarHeight: 72,
        title: Row(children: [
          Container(
            decoration: BoxDecoration(
                color: const Color(0xff23698b),
                borderRadius: BorderRadius.circular(12)),
            padding: const EdgeInsets.all(9),
            child: const Icon(Icons.forum_outlined, size: 22),
          ),
          const SizedBox(width: 11),
          const Flexible(
              child: Text('Campus Feedback',
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontWeight: FontWeight.w800, fontSize: 19))),
        ]),
        actions: [
          if (user != null)
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: TextButton.icon(
                  onPressed: busy ? null : signOut,
                  style: TextButton.styleFrom(foregroundColor: Colors.white),
                  icon: const Icon(Icons.logout, size: 18),
                  label: const Text('Sign out')),
            )
          else if (wide)
            const Padding(
                padding: EdgeInsets.only(right: 24),
                child: Center(
                    child: Text('STUDENT SERVICES PORTAL',
                        style: TextStyle(
                            color: Color(0xffbfd5ec),
                            letterSpacing: 1.25,
                            fontSize: 12)))),
        ],
      ),
      body: user == null ? loginPage(wide) : dashboard(wide),
    );
  }

  Widget loginPage(bool wide) {
    final intro = Container(
      padding: EdgeInsets.all(wide ? 40 : 24),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(22),
        gradient: const LinearGradient(
            colors: [navy, Color(0xff176673)],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight),
      ),
      child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.account_balance_outlined,
                size: 42, color: Color(0xffabdeda)),
            const SizedBox(height: 22),
            Text('Student Feedback\nRouting System',
                style: TextStyle(
                    color: Colors.white,
                    fontSize: wide ? 39 : 29,
                    height: 1.12,
                    fontWeight: FontWeight.w800)),
            const SizedBox(height: 15),
            const Text(
                'Send feedback to the responsible office and track its response.',
                style: TextStyle(
                    color: Color(0xffd9e9ee), fontSize: 16, height: 1.5)),
            if (wide) const SizedBox(height: 27),
            if (wide)
              const Text('Christian De vera',
                  style: TextStyle(color: Color(0xffb9e3e0))),
          ]),
    );
    final form = panel(Form(
      key: loginForm,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('Sign in', style: Theme.of(context).textTheme.headlineMedium),
        const SizedBox(height: 7),
        const Text('Enter your campus demo account details.',
            style: TextStyle(color: muted)),
        const SizedBox(height: 22),
        TextFormField(
            controller: username,
            autofillHints: const [AutofillHints.username],
            decoration: const InputDecoration(
                labelText: 'Username', prefixIcon: Icon(Icons.person_outline)),
            validator: (value) =>
                value?.trim().isEmpty ?? true ? 'Enter a username.' : null),
        const SizedBox(height: 14),
        TextFormField(
            controller: password,
            autofillHints: const [AutofillHints.password],
            obscureText: true,
            onFieldSubmitted: (_) => signIn(),
            decoration: const InputDecoration(
                labelText: 'Password', prefixIcon: Icon(Icons.lock_outline)),
            validator: (value) =>
                value?.isEmpty ?? true ? 'Enter a password.' : null),
        const SizedBox(height: 17),
        if (error.isNotEmpty) alert(error, isError: true),
        FilledButton.icon(
            onPressed: busy ? null : signIn,
            icon: const Icon(Icons.arrow_forward),
            label: Text(busy ? 'Signing in…' : 'Continue'),
            style:
                FilledButton.styleFrom(minimumSize: const Size.fromHeight(48))),
      ]),
    ));
    return Center(
        child: SingleChildScrollView(
      padding: EdgeInsets.all(wide ? 36 : 16),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 1050),
        child: wide
            ? Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
                Expanded(flex: 6, child: intro),
                const SizedBox(width: 24),
                Expanded(flex: 4, child: form),
              ])
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [intro, const SizedBox(height: 16), form]),
      ),
    ));
  }

  List<(IconData, String)> get tabs => [
        (Icons.dashboard_outlined, student ? 'My feedback' : 'Case queue'),
        if (student) (Icons.edit_note, 'New feedback'),
        (Icons.bar_chart_outlined, 'Trend summary'),
        if (admin) (Icons.history, 'Audit activity'),
      ];

  void select(int index) {
    setState(() {
        view = index;
        notice = '';
        error = '';
      });
    unawaited(refresh());
  }

  Widget dashboard(bool wide) {
    final content = SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(
          wide ? 34 : 16, wide ? 29 : 14, wide ? 34 : 16, 32),
      child: Center(
          child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 1100),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          hero(wide),
          if (busy)
            const Padding(
                padding: EdgeInsets.only(top: 10),
                child: LinearProgressIndicator()),
          if (notice.isNotEmpty) alert(notice),
          if (error.isNotEmpty) alert(error, isError: true),
          const SizedBox(height: 20),
          if (view == 0)
            queue()
          else if (student && view == 1)
            submission()
          else if (admin && view == 2)
            activity()
          else
            trends(),
          const SizedBox(height: 19),
          const Text('Student Feedback Routing System  /  Christian De vera',
              style: TextStyle(color: muted, fontSize: 12)),
        ]),
      )),
    );
    if (!wide) {
      return Column(children: [
        Material(
            color: Colors.white,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              child: Row(children: [
                for (var i = 0; i < tabs.length; i++)
                  Padding(
                      padding: const EdgeInsets.only(right: 5),
                      child: ChoiceChip(
                          label: Text(tabs[i].$2),
                          selected: view == i,
                          onSelected: (_) => select(i))),
              ]),
            )),
        Expanded(child: content),
      ]);
    }
    return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Container(
        width: 228,
        color: Colors.white,
        padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 23),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const Padding(
              padding: EdgeInsets.fromLTRB(13, 5, 0, 13),
              child: Text('WORKSPACE',
                  style: TextStyle(
                      color: muted,
                      fontSize: 11,
                      letterSpacing: 1.35,
                      fontWeight: FontWeight.w800))),
          for (var i = 0; i < tabs.length; i++)
            Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: ListTile(
                  selected: view == i,
                  selectedTileColor: const Color(0xffe8f1fc),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(11)),
                  leading: Icon(tabs[i].$1, size: 21),
                  title: Text(tabs[i].$2,
                      style: const TextStyle(
                          fontWeight: FontWeight.w700, fontSize: 14)),
                  onTap: () => select(i),
                )),
          const Spacer(),
          const Divider(height: 24),
          Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10),
              child: Text(roleTitle,
                  style: const TextStyle(
                      color: navy, fontWeight: FontWeight.w800))),
          if ((user?['office'] as String? ?? '').isNotEmpty)
            Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10),
                child: Text(user!['office'] as String,
                    style: const TextStyle(color: muted))),
        ]),
      ),
      const VerticalDivider(width: 1, color: Color(0xffdce5ef)),
      Expanded(child: content),
    ]);
  }

  Widget hero(bool wide) {
    final office = user?['office'] as String? ?? '';
    return Container(
      padding: EdgeInsets.all(wide ? 27 : 19),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(19),
        gradient: const LinearGradient(colors: [navy, Color(0xff176673)]),
      ),
      child: Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          runSpacing: 14,
          spacing: 16,
          children: [
            Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(tabs[view].$2,
                      style: TextStyle(
                          fontSize: wide ? 29 : 23,
                          color: Colors.white,
                          fontWeight: FontWeight.w800)),
                  const SizedBox(height: 5),
                  Text(office.isEmpty ? roleTitle : '$roleTitle  /  $office',
                      style: const TextStyle(
                          color: Color(0xffd1e9eb), fontSize: 14)),
                ]),
            OutlinedButton.icon(
                onPressed: busy ? null : () => task(load),
                icon: const Icon(Icons.refresh, size: 18),
                label: const Text('Refresh'),
                style: OutlinedButton.styleFrom(
                    foregroundColor: Colors.white,
                    side: const BorderSide(color: Color(0xff90b9c7)))),
          ]),
    );
  }

  Widget panel(Widget child) => Container(
        padding: const EdgeInsets.all(21),
        decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: const Color(0xffdbe4ee)),
            boxShadow: const [
              BoxShadow(
                  color: Color(0x090b294d),
                  blurRadius: 15,
                  offset: Offset(0, 5))
            ]),
        child: child,
      );

  Widget alert(String text, {bool isError = false}) => Semantics(
        liveRegion: true,
        child: Container(
          margin: const EdgeInsets.only(top: 9, bottom: 3),
          padding: const EdgeInsets.all(11),
          decoration: BoxDecoration(
              color:
                  isError ? const Color(0xffffe5e6) : const Color(0xffe0f6ef),
              borderRadius: BorderRadius.circular(9)),
          child: Text(text,
              style: TextStyle(
                  color: isError ? const Color(0xff8b1724) : teal,
                  fontWeight: FontWeight.w700)),
        ),
      );

  Widget metrics() => LayoutBuilder(builder: (context, constraints) {
        final columns = constraints.maxWidth >= 700 ? 4 : 2;
        final width = (constraints.maxWidth - (columns - 1) * 10) / columns;
        return Wrap(spacing: 10, runSpacing: 10, children: [
          for (final item in [
            ('Total cases', 'total', Icons.inbox_outlined),
            ('Closed', 'closed', Icons.task_alt),
            ('Escalated', 'escalated', Icons.flag_outlined),
            ('Manual review', 'manual', Icons.support_agent),
          ])
            SizedBox(
                width: width,
                child: panel(Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(item.$3, color: blue, size: 21),
                    const SizedBox(height: 5),
                    Text('${summary[item.$2] ?? 0}',
                        style: const TextStyle(
                            fontSize: 24, fontWeight: FontWeight.w800)),
                    Text(item.$1,
                        style: const TextStyle(color: muted, fontSize: 12)),
                  ],
                ))),
        ]);
      });

  Widget queue() =>
      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        metrics(),
        const SizedBox(height: 18),
        panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(student ? 'Feedback history' : 'Assigned cases',
              style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 9),
          if (records.isEmpty)
            Padding(
                padding: const EdgeInsets.symmetric(vertical: 16),
                child: Text(
                    student
                        ? 'No feedback submitted yet.'
                        : 'No cases in this queue.',
                    style: const TextStyle(color: muted))),
          for (final record in records) caseTile(record),
        ])),
      ]);

  Widget pill(String label, {bool active = false}) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
            color: active ? const Color(0xffffeccd) : const Color(0xffe7f1f8),
            borderRadius: BorderRadius.circular(10)),
        child: Text(label,
            style: TextStyle(
                color: active ? const Color(0xff764301) : blue,
                fontSize: 12,
                fontWeight: FontWeight.w700)),
      );

  Widget caseTile(Data record) {
    final status = record['status'] as String;
    final delivery = record['delivery'] as String;
    final label = caseLabel(record['id']);
    return Container(
      margin: const EdgeInsets.only(top: 8),
      decoration: BoxDecoration(
          color: const Color(0xfff8fafd),
          borderRadius: BorderRadius.circular(11)),
      child: ExpansionTile(
        key: ValueKey(record['id']),
        tilePadding: const EdgeInsets.symmetric(horizontal: 13, vertical: 5),
        childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
        shape: const Border(),
        collapsedShape: const Border(),
        leading: const Icon(Icons.receipt_long_outlined, color: blue),
        title: Text('$label  /  ${record['category']}',
            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800)),
        subtitle:
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(record['office'] as String,
              style: const TextStyle(color: muted)),
          const SizedBox(height: 5),
          Wrap(spacing: 5, runSpacing: 5, children: [
            pill(statuses[status] ?? status),
            pill(statuses[delivery] ?? delivery,
                active: delivery == 'manual_review'),
            if (record['escalated'] == 1) pill('Escalated', active: true),
          ]),
        ]),
        children: [
          Align(
              alignment: Alignment.centerLeft,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(record['message'] as String),
                  if ((record['response'] as String? ?? '').isNotEmpty)
                    Padding(
                        padding: const EdgeInsets.only(top: 7),
                        child: Text('Office response: ${record['response']}')),
                  const SizedBox(height: 6),
                  Text(
                      '${timeLabel(record['created'])}  /  ${record['attempts']} delivery attempts'
                      '${record['reminded'] == 1 ? '  /  Reminder recorded' : ''}',
                      style: const TextStyle(fontSize: 12, color: muted)),
                  const SizedBox(height: 9),
                  Wrap(spacing: 9, runSpacing: 5, children: [
                    OutlinedButton(
                        onPressed:
                            busy ? null : () => history(record['id'] as int),
                        child: const Text('Case history')),
                    if (canUpdate && status == 'routed')
                      action(record, 'acknowledged', 'Acknowledge'),
                    if (canUpdate && status == 'acknowledged')
                      action(record, 'responded', 'Respond'),
                    if (canUpdate && status == 'responded')
                      action(record, 'closed', 'Close case'),
                    if (admin && delivery == 'manual_review')
                      FilledButton(
                          onPressed: busy
                              ? null
                              : () => task(() async {
                                    await api.call(
                                        '/feedback/${record['id']}/resolve',
                                        method: 'POST');
                                    notice = '$label marked manually resolved.';
                                    await load();
                                  }),
                          child: const Text('Resolve delivery')),
                  ]),
                ],
              )),
        ],
      ),
    );
  }

  Widget action(Data record, String status, String label) => FilledButton(
        onPressed: busy
            ? null
            : () async {
                final response =
                    status == 'responded' ? await responseDialog() : null;
                if (status == 'responded' && response == null) return;
                await task(() async {
                  await api.call('/feedback/${record['id']}',
                      method: 'PATCH',
                      body: {
                        'status': status,
                        if (response != null) 'response': response,
                      });
                  notice =
                      '${caseLabel(record['id'])} updated to ${statuses[status]}.';
                  await load();
                });
              },
        child: Text(label),
      );

  Future<String?> responseDialog() => showDialog<String>(
        context: context,
        builder: (_) => const ResponseDialog(),
      );

  Future<void> history(int id) => task(() async {
        final events =
            (await api.call('/feedback/$id/audit') as List).cast<Data>();
        if (!mounted) return;
        await showDialog<void>(
            context: context,
            builder: (context) => AlertDialog(
                  title: Text('${caseLabel(id)} history'),
                  content: SizedBox(
                      width: 440,
                      child: SingleChildScrollView(
                          child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          for (final event in events) eventTile(event)
                        ],
                      ))),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(context),
                        child: const Text('Done'))
                  ],
                ));
      });

  Widget submission() => panel(Form(
        key: submitForm,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Submit student feedback',
              style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 7),
          const Text(
              'Choose a category so the system can send the case to the correct office.',
              style: TextStyle(color: muted)),
          const SizedBox(height: 17),
          DropdownButtonFormField<String>(
            initialValue: category,
            decoration: const InputDecoration(labelText: 'Category'),
            items: [
              for (final entry in categories)
                DropdownMenuItem(value: entry, child: Text(entry))
            ],
            onChanged: busy ? null : (value) => category = value!,
          ),
          const SizedBox(height: 13),
          TextFormField(
              controller: feedback,
              minLines: 4,
              maxLines: 6,
              maxLength: 500,
              decoration: const InputDecoration(
                  labelText: 'Feedback message', alignLabelWithHint: true),
              validator: validateMessage),
          if (user?['demo_controls'] == true) ...[
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              initialValue: mode,
              decoration:
                  const InputDecoration(labelText: 'Demo delivery scenario'),
              items: const [
                DropdownMenuItem(
                    value: 'normal', child: Text('Normal delivery')),
                DropdownMenuItem(
                    value: 'transient', child: Text('Temporary failure')),
                DropdownMenuItem(
                    value: 'permanent', child: Text('Permanent failure')),
              ],
              onChanged: busy ? null : (value) => mode = value!,
            ),
          ],
          const SizedBox(height: 16),
          FilledButton.icon(
              onPressed: busy ? null : submit,
              icon: const Icon(Icons.send_outlined),
              label: const Text('Submit feedback')),
        ]),
      ));

  Widget trends() {
    final counts = (summary['by_category'] as Data?) ?? {};
    final total = (summary['total'] as int?) ?? 0;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      metrics(),
      const SizedBox(height: 17),
      panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('Cases by category',
            style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 13),
        for (final label in categories) ...[
          Text('$label  /  ${counts[label] ?? 0}',
              style: const TextStyle(fontWeight: FontWeight.w700)),
          Padding(
              padding: const EdgeInsets.only(top: 5, bottom: 12),
              child: LinearProgressIndicator(
                  value:
                      total == 0 ? 0 : ((counts[label] as int? ?? 0) / total),
                  minHeight: 7,
                  borderRadius: BorderRadius.circular(10))),
        ],
      ])),
    ]);
  }

  Widget eventTile(Data event) => ListTile(
        dense: true,
        contentPadding: EdgeInsets.zero,
        leading: const Icon(Icons.circle_outlined, size: 15, color: blue),
        title: Text((event['event'] as String).replaceAll('_', ' ')),
        subtitle: Text(
            '${event['feedback_id'] == null ? '' : '${caseLabel(event['feedback_id'])}  /  '}'
            '${timeLabel(event['at'])}'),
      );

  Widget activity() =>
      panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(
            alignment: WrapAlignment.spaceBetween,
            spacing: 10,
            runSpacing: 8,
            children: [
              Text('Routing and delivery events',
                  style: Theme.of(context).textTheme.titleLarge),
              OutlinedButton(
                  onPressed: busy
                      ? null
                      : () => task(() async {
                            await api.call('/worker/run', method: 'POST');
                            await load();
                          }),
                  child: const Text('Run worker')),
            ]),
        if (audit.isEmpty)
          const Padding(
              padding: EdgeInsets.all(10),
              child: Text('No activity recorded.')),
        for (final event in audit) eventTile(event),
      ]));
}

String? validateMessage(String? value) {
  final length = value?.trim().length ?? 0;
  return length < 5 || length > 500 ? 'Use 5 to 500 characters.' : null;
}

class ResponseDialog extends StatefulWidget {
  const ResponseDialog({super.key});
  @override
  State<ResponseDialog> createState() => _ResponseDialogState();
}

class _ResponseDialogState extends State<ResponseDialog> {
  final response = TextEditingController();
  final form = GlobalKey<FormState>();
  @override
  void dispose() {
    response.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Record office response'),
        content: SizedBox(
            width: 440,
            child: Form(
                key: form,
                child: TextFormField(
                  controller: response,
                  autofocus: true,
                  minLines: 3,
                  maxLines: 5,
                  maxLength: 500,
                  validator: validateMessage,
                  decoration:
                      const InputDecoration(labelText: 'Office response'),
                ))),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel')),
          FilledButton(
              onPressed: () {
                if (form.currentState!.validate())
                  Navigator.pop(context, response.text.trim());
              },
              child: const Text('Save response')),
        ],
      );
}
