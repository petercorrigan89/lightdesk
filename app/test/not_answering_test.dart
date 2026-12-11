// A light that isn't answering says so in words, and says when the desk is looking for it (7 Dec: after the router
// moved the islands, Peter couldn't tell a light on its way back from a broken one).
import 'package:flutter_test/flutter_test.dart';
import 'package:lightdesk_remote/desk.dart';

void main() {
  test('answering lights show nothing', () {
    expect(notAnswering({'online': true, 'finding': false}), isNull);
    expect(notAnswering(null), isNull);
  });
  test('a light the desk is looking for says so', () {
    expect(notAnswering({'online': false, 'finding': true}), 'Not responding · looking for it');
  });
  test('one it cannot look for only says it is not responding', () {
    expect(notAnswering({'online': false, 'finding': false}), 'Not responding');
    expect(notAnswering({'online': false}), 'Not responding');   // (a desk from before 7 Dec)
  });
  test('a fixture says looking for it when the desk looks for any of its lights', () {
    final idle = {'online': false, 'finding': false};
    final sought = {'online': false, 'finding': true};
    expect(notAnsweringOf([idle, sought]), 'Not responding · looking for it');
    expect(notAnsweringOf([idle, idle]), 'Not responding');
    expect(notAnsweringOf([{'online': true}, sought]), isNull);   // one answers: the row isn't "not answering"
    expect(notAnsweringOf([]), isNull);
  });
}
