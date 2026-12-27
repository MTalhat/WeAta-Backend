import '../api.dart';

/// A ready question. [tool] is what answers it when the AI cannot be reached: the same record,
/// without the AI's sentence. Questions that need the AI's judgement have none.
typedef Question = ({String text, String? tool, Json args});

Question _q(String text, [String? tool, Json args = const {}]) => (text: text, tool: tool, args: args);

final areas = <String, List<Question>>{
  'Clubs': [
    _q('Is there a club for me?', 'search_clubs'),
    _q('I like coding, which club should I join?', 'search_clubs', {'query': 'teknoloji'}),
    _q('What are the clubs doing this week?', 'search_events', {'this_week': true}),
    _q('Which events can I join without being a member?'),
    _q('Find an event that does not clash with my classes'),
    _q('Is there an event where I can meet graduates?', 'search_events', {'query': 'mezun'}),
  ],
  'Exams': [
    _q('When and where is my first final?', 'exam_calendar'),
    _q('Which course am I at risk of failing?'),
    _q('What is the least I need in my finals to pass?'),
    _q('Make a finals plan with 2 hours a day', 'prepare_study_schedule', {'daily_minutes': 120}),
    _q('Quiz me on my slides'),
  ],
  'Courses': [
    _q('What time are my classes tomorrow?', 'my_timetable', {'day': 'tomorrow'}),
    _q('Which days of the week am I free?', 'my_timetable'),
    _q('In which course am I running out of absences?', 'my_attendance'),
    _q('What is my GPA, and which course lowers it most?', 'my_transcript'),
    _q('Which courses should I take next semester?', 'suggest_registration'),
  ],
  'Actions': [
    _q('Sign me up for the AI Club', 'prepare_membership', {'club_id': 'KULUP-0001', 'operation': 'join'}),
    _q('Ask my advisor for an appointment'),
    _q('Prepare a student certificate for me', 'prepare_document', {'kind': 'student_certificate'}),
    _q('Prepare my transcript in English', 'prepare_document', {'kind': 'transcript', 'language': 'en'}),
    _q('Keep my Friday free and prepare my course registration', 'prepare_registration', {'free_day': 'Friday'}),
  ],
  'Campus': [
    _q('Is there a free desk in the library?', 'campus_info', {'section': 'library'}),
    _q('Where is the shortest food queue?', 'campus_info', {'section': 'meal'}),
    _q('What is on at campus this week?', 'search_events', {'this_week': true}),
  ],
};
