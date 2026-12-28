import '../api.dart';

/// A ready question. [tool] is what answers it when the AI cannot be reached: the same record,
/// without the AI's sentence. Questions that need the AI's judgement have none.
typedef Question = ({String text, String? tool, Json args});

Question _q(String text, [String? tool, Json args = const {}]) => (text: text, tool: tool, args: args);

final areas = <String, List<Question>>{
  'Exams': [
    _q('What exams are coming up?', 'exam_calendar'),
    _q('Do I have an exam this week?', 'exam_calendar', {'window': 'this_week'}),
    _q('What do I need in the finals to pass?', 'my_grades'),
    _q('Prepare a study schedule for my exams', 'prepare_study_schedule'),
    _q('What is my study plan for today?', 'study_progress'),
    _q('Ask me a question from my slides'),
  ],
  'Courses': [
    _q('What classes do I have today?', 'my_timetable', {'day': 'today'}),
    _q('What is my weekly schedule?', 'my_timetable'),
    _q('What are my grades?', 'my_grades'),
    _q('What is my GPA?', 'my_transcript'),
    _q('How is my attendance?', 'my_attendance'),
    _q('What should I take next semester?', 'suggest_registration'),
  ],
  'Clubs': [
    _q('Which clubs are there?', 'search_clubs'),
    _q('What are the upcoming events?', 'search_events'),
    _q('Are there any events this week?', 'search_events', {'this_week': true}),
    _q('Which clubs am I a member of?', 'search_clubs'),
    _q('Recommend a club for me', 'search_clubs'),
  ],
  'Actions': [
    _q('Prepare a student certificate', 'prepare_document', {'kind': 'student_certificate'}),
    _q('Prepare my transcript', 'prepare_document', {'kind': 'transcript'}),
    _q('Prepare my course registration', 'prepare_registration'),
    _q('Write a message to my advisor'),
  ],
  'Campus': [
    _q('Is there a free desk in the library?', 'campus_info', {'section': 'library'}),
    _q('How long is the cafeteria queue?', 'campus_info', {'section': 'meal'}),
    _q('How crowded is the campus?', 'campus_info', {'section': 'meal'}),
  ],
};
