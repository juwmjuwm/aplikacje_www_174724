"""REST API contract tests for scheduling resources."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import Lesson, Room, StudentGroup, Subject, Timetable


def api_reverse(name, args=None):
    """Resolve a scheduling route under the canonical /api/ prefix."""
    return reverse(name, args=args).replace("/timetables/", "/api/", 1)


class SchedulingAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.planner = user_model.objects.create_user("planner", "SecurePass1!", first_name="Pat", last_name="Plan")
        cls.teacher = user_model.objects.create_user("teacher", "SecurePass1!", first_name="Tina", last_name="Nowak")
        cls.viewer = user_model.objects.create_user("viewer", "SecurePass1!", first_name="Vera", last_name="View")
        cls.admin = user_model.objects.create_superuser("admin", "SecurePass1!", first_name="Ada", last_name="Admin")
        planner_group = Group.objects.create(name="PLANNER")
        teacher_group = Group.objects.create(name="TEACHER")
        cls.planner.groups.add(planner_group)
        cls.teacher.groups.add(teacher_group)

    def authenticate(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def make_lesson_data(self, **changes):
        timetable = Timetable.objects.create(name="Autumn")
        group = StudentGroup.objects.create(name="Class A", size=20)
        subject = Subject.objects.create(name="Math")
        room = Room.objects.create(name="101", capacity=30)
        data = {
            "timetable": timetable.pk,
            "student_group": group.pk,
            "subject": subject.pk,
            "teacher": self.teacher.pk,
            "room": room.pk,
            "weekday": "MON",
            "start_time": "09:00:00",
            "end_time": "10:00:00",
        }
        data.update(changes)
        return data

    def test_given_planner_and_valid_room_when_created_then_returns_room_body(self):
        # Given
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("room-list"), {"name": "Lab", "capacity": 25}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data, {"id": response.data["id"], "name": "Lab", "capacity": 25, "lessons_count": 0})
        self.assertTrue(Room.objects.filter(pk=response.data["id"]).exists())

    def test_given_planner_and_group_when_created_then_returns_group_body(self):
        # Given
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("studentgroup-list"), {"name": "Class A", "size": 20}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data, {"id": response.data["id"], "name": "Class A", "size": 20, "lessons_count": 0})
        self.assertTrue(StudentGroup.objects.filter(pk=response.data["id"]).exists())

    def test_given_planner_and_timetable_when_created_then_returns_ownerless_body(self):
        # Given
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("timetable-list"), {"name": "Autumn"}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            response.data,
            {"id": response.data["id"], "name": "Autumn", "description": "", "lessons_count": 0},
        )
        self.assertTrue(Timetable.objects.filter(pk=response.data["id"]).exists())

    def test_given_room_when_retrieved_then_returns_its_body(self):
        # Given
        room = Room.objects.create(name="Lab", capacity=25)
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("room-detail", args=[room.pk]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"id": room.pk, "name": "Lab", "capacity": 25, "lessons_count": 0})

    def test_given_rooms_when_listed_with_page_size_then_returns_paginated_body(self):
        # Given
        Room.objects.bulk_create([Room(name=f"Room {number:02}", capacity=20) for number in range(3)])
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("room-list"), {"size": 2, "page": 2})

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 3)
        self.assertIsNone(response.data["next"])
        self.assertIn("size=2", response.data["previous"])
        self.assertEqual(
            response.data["results"],
            [{"id": Room.objects.get(name="Room 02").pk, "name": "Room 02", "capacity": 20, "lessons_count": 0}],
        )

    def test_given_invalid_page_size_when_listing_rooms_then_returns_field_error(self):
        # Given
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("room-list"), {"size": 0})

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"size": ["Enter a positive integer."]})

    def test_given_subject_description_when_searched_then_returns_only_match(self):
        # Given
        match = Subject.objects.create(name="Science", description="Intro to Biology")
        Subject.objects.create(name="History")
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("subject-list"), {"search": "biology"})

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"count": 1, "next": None, "previous": None, "results": [
            {"id": match.pk, "name": "Science", "description": "Intro to Biology", "lessons_count": 0},
        ]})

    def test_given_teacher_and_viewer_when_listing_teachers_then_returns_teacher_only(self):
        # Given
        self.authenticate(self.viewer)

        # When
        response = self.client.get("/api/teachers/")

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"count": 1, "next": None, "previous": None, "results": [
            {"id": self.teacher.pk, "username": "teacher", "first_name": "Tina", "last_name": "Nowak", "roles": ["TEACHER"]},
        ]})

    def test_given_teacher_directory_when_posted_to_then_returns_method_error(self):
        # Given
        self.authenticate(self.planner)

        # When
        response = self.client.post("/api/teachers/", {"name": "Other"}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(response.data, {"detail": 'Method "POST" not allowed.'})

    def test_given_viewer_when_creating_room_then_returns_forbidden(self):
        # Given
        self.authenticate(self.viewer)

        # When
        response = self.client.post(api_reverse("room-list"), {"name": "Lab", "capacity": 25}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data, {"detail": "You do not have permission to perform this action."})
        self.assertEqual(Room.objects.count(), 0)

    def test_given_no_token_when_listing_rooms_then_returns_unauthorized(self):
        # Given
        Room.objects.create(name="Lab", capacity=25)

        # When
        response = self.client.get(api_reverse("room-list"))

        # Then
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data, {"detail": "Authentication credentials were not provided."})

    def test_given_planner_and_room_when_patched_then_returns_updated_body(self):
        # Given
        room = Room.objects.create(name="Lab", capacity=25)
        self.authenticate(self.planner)

        # When
        response = self.client.patch(api_reverse("room-detail", args=[room.pk]), {"capacity": 30}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"id": room.pk, "name": "Lab", "capacity": 30, "lessons_count": 0})

    def test_given_room_when_fully_updated_by_planner_then_returns_replacement_body(self):
        # Given
        room = Room.objects.create(name="Lab", capacity=25)
        self.authenticate(self.planner)

        # When
        response = self.client.put(api_reverse("room-detail", args=[room.pk]), {"name": "Lecture", "capacity": 40}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"id": room.pk, "name": "Lecture", "capacity": 40, "lessons_count": 0})

    def test_given_room_when_deleted_by_planner_then_returns_empty_body(self):
        # Given
        room = Room.objects.create(name="Lab", capacity=25)
        self.authenticate(self.planner)

        # When
        response = self.client.delete(api_reverse("room-detail", args=[room.pk]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(response.content, b"")
        self.assertFalse(Room.objects.filter(pk=room.pk).exists())

    def test_given_missing_room_when_retrieved_then_returns_not_found(self):
        # Given
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("room-detail", args=[999]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data, {"detail": "No Room matches the given query."})

    def test_given_unknown_api_path_when_requested_then_returns_json_error(self):
        # Given
        self.authenticate(self.viewer)

        # When
        response = self.client.get("/api/no-such-resource/")

        # Then
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json(), {"detail": "API endpoint not found."})

    def test_given_valid_relationships_when_creating_lesson_then_returns_ids(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("lesson-list"), data, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["timetable"]["id"], data["timetable"])
        self.assertEqual(response.data["student_group"]["id"], data["student_group"])
        self.assertEqual(response.data["subject"]["id"], data["subject"])
        self.assertEqual(response.data["teacher"]["id"], data["teacher"])
        self.assertEqual(response.data["room"]["id"], data["room"])
        self.assertEqual(response.data["weekday"], data["weekday"])
        self.assertEqual(response.data["start_time"], data["start_time"])
        self.assertEqual(response.data["end_time"], data["end_time"])
        self.assertEqual(response.data["duration_minutes"], 60)
        self.assertEqual(response.data["room_utilization_percentage"], 66.7)
        self.assertEqual(Lesson.objects.count(), 1)

    def test_given_lesson_when_retrieved_then_returns_relationship_ids(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        created = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)

        # When
        response = self.client.get(api_reverse("lesson-detail", args=[created.data["id"]]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, created.data)

    def test_given_invalid_interval_when_creating_lesson_then_returns_field_error(self):
        # Given
        data = self.make_lesson_data(end_time="09:00:00")
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("lesson-list"), data, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"end_time": ["End time must be later than start time."]})
        self.assertEqual(Lesson.objects.count(), 0)

    def test_given_non_teacher_id_when_creating_lesson_then_returns_teacher_error(self):
        # Given
        data = self.make_lesson_data(teacher=self.viewer.pk)
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("lesson-list"), data, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teacher", response.data)
        self.assertEqual(Lesson.objects.count(), 0)

    def test_given_booked_room_when_creating_overlapping_lesson_then_returns_conflict_field(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        first = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        other_group = StudentGroup.objects.create(name="Class B", size=20)
        other_teacher = get_user_model().objects.create_user("teacher2", "SecurePass1!", first_name="Tom", last_name="Tutor")
        other_teacher.groups.add(Group.objects.get(name="TEACHER"))
        data.update(student_group=other_group.pk, teacher=other_teacher.pk, start_time="09:30:00", end_time="10:30:00")

        # When
        response = self.client.post(api_reverse("lesson-list"), data, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"room": ["Room is already booked for this time."]})
        self.assertEqual(Lesson.objects.count(), 1)

    def test_given_room_used_by_lesson_when_deleted_then_returns_conflict(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        self.assertEqual(self.client.post(api_reverse("lesson-list"), data, format="json").status_code, status.HTTP_201_CREATED)

        # When
        response = self.client.delete(api_reverse("room-detail", args=[data["room"]]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data, {"detail": "Related lessons prevent deletion of this resource."})

    def test_given_owner_field_when_creating_timetable_then_returns_field_error(self):
        # Given
        self.authenticate(self.planner)

        # When
        response = self.client.post(api_reverse("timetable-list"), {"name": "Autumn", "owner": self.planner.pk}, format="json")

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"owner": ["This field is not allowed."]})
        self.assertEqual(Timetable.objects.count(), 0)

    def test_given_rooms_when_filtered_by_capacity_range_and_searched_then_returns_paginated_matches(self):
        # Given
        Room.objects.create(name="Small Lab", capacity=15)
        match_1 = Room.objects.create(name="Lab A", capacity=25)
        match_2 = Room.objects.create(name="Lab B", capacity=35)
        Room.objects.create(name="Large Lab", capacity=60)
        Room.objects.create(name="Lecture Hall", capacity=30)
        self.authenticate(self.viewer)

        # When
        response = self.client.get(
            api_reverse("room-list"),
            {"min_capacity": 20, "max_capacity": 40, "search": "Lab", "size": 1, "page": 2},
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(
            response.data["results"],
            [{"id": match_2.pk, "name": "Lab B", "capacity": 35, "lessons_count": 0}],
        )
        self.assertNotEqual(match_1.pk, match_2.pk)

    def test_given_lessons_when_filtered_by_time_and_capacity_ranges_then_returns_matching_lessons(self):
        # Given
        data = self.make_lesson_data()
        timetable = Timetable.objects.get(pk=data["timetable"])
        group = StudentGroup.objects.get(pk=data["student_group"])
        subject = Subject.objects.get(pk=data["subject"])
        large_room = Room.objects.get(pk=data["room"])
        small_room = Room.objects.create(name="Small Room", capacity=20)
        Lesson.objects.create(
            timetable=timetable,
            student_group=group,
            subject=subject,
            teacher=self.teacher,
            room=small_room,
            weekday="MON",
            start_time="08:00:00",
            end_time="09:00:00",
        )
        matching_lesson = Lesson.objects.create(
            timetable=timetable,
            student_group=group,
            subject=subject,
            teacher=self.teacher,
            room=large_room,
            weekday="TUE",
            start_time="10:00:00",
            end_time="11:30:00",
        )
        self.authenticate(self.viewer)

        # When
        response = self.client.get(
            api_reverse("lesson-list"),
            {
                "start_time_from": "09:00:00",
                "start_time_to": "12:00:00",
                "min_room_capacity": 25,
                "search": "Math",
            },
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], matching_lesson.pk)

    def test_given_planner_and_free_slot_when_rescheduling_lesson_then_updates_slot(self):
        # Given
        data = self.make_lesson_data()
        new_room = Room.objects.create(name="202", capacity=35)
        self.authenticate(self.planner)
        created = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        lesson_id = created.data["id"]

        # When
        response = self.client.post(
            api_reverse("lesson-reschedule", args=[lesson_id]),
            {
                "weekday": "WED",
                "start_time": "11:00:00",
                "end_time": "12:30:00",
                "room": new_room.pk,
            },
            format="json",
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["weekday"], "WED")
        self.assertEqual(response.data["room"]["id"], new_room.pk)
        self.assertEqual(response.data["duration_minutes"], 90)
        lesson = Lesson.objects.get(pk=lesson_id)
        self.assertEqual(lesson.weekday, "WED")
        self.assertEqual(lesson.room_id, new_room.pk)

    def test_given_booked_slot_when_rescheduling_lesson_then_returns_conflict(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        first = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        other_group = StudentGroup.objects.create(name="Class B", size=15)
        other_teacher = get_user_model().objects.create_user("teacher3", "SecurePass1!", first_name="Tim", last_name="Bell")
        other_teacher.groups.add(Group.objects.get(name="TEACHER"))
        second = self.client.post(
            api_reverse("lesson-list"),
            {
                **data,
                "student_group": other_group.pk,
                "teacher": other_teacher.pk,
                "weekday": "THU",
                "start_time": "13:00:00",
                "end_time": "14:00:00",
            },
            format="json",
        )
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)

        # When
        response = self.client.post(
            api_reverse("lesson-reschedule", args=[second.data["id"]]),
            {
                "weekday": "MON",
                "start_time": "09:30:00",
                "end_time": "10:30:00",
            },
            format="json",
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data, {"room": ["Room is already booked for this time."]})
        lesson = Lesson.objects.get(pk=second.data["id"])
        self.assertEqual(lesson.weekday, "THU")

    def test_given_small_room_when_rescheduling_lesson_then_returns_validation_error(self):
        # Given
        data = self.make_lesson_data()
        small_room = Room.objects.create(name="Tiny", capacity=10)
        self.authenticate(self.planner)
        created = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)

        # When
        response = self.client.post(
            api_reverse("lesson-reschedule", args=[created.data["id"]]),
            {
                "weekday": "FRI",
                "start_time": "10:00:00",
                "end_time": "11:00:00",
                "room": small_room.pk,
            },
            format="json",
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"room": ["Room capacity is smaller than the student group size."]})

    def test_given_viewer_when_rescheduling_lesson_then_returns_forbidden(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        created = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.authenticate(self.viewer)

        # When
        response = self.client.post(
            api_reverse("lesson-reschedule", args=[created.data["id"]]),
            {"weekday": "FRI", "start_time": "10:00:00", "end_time": "11:00:00"},
            format="json",
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_given_no_token_when_rescheduling_lesson_then_returns_unauthorized(self):
        # Given
        data = self.make_lesson_data()
        self.authenticate(self.planner)
        created = self.client.post(api_reverse("lesson-list"), data, format="json")
        self.client.credentials()

        # When
        response = self.client.post(
            api_reverse("lesson-reschedule", args=[created.data["id"]]),
            {"weekday": "FRI", "start_time": "10:00:00", "end_time": "11:00:00"},
            format="json",
        )

        # Then
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_given_timetable_with_lessons_when_requesting_stats_then_returns_orm_aggregations(self):
        # Given
        data = self.make_lesson_data()
        timetable = Timetable.objects.get(pk=data["timetable"])
        group_1 = StudentGroup.objects.get(pk=data["student_group"])
        group_2 = StudentGroup.objects.create(name="Class B", size=10)
        subject = Subject.objects.get(pk=data["subject"])
        room_1 = Room.objects.get(pk=data["room"])
        room_2 = Room.objects.create(name="102", capacity=20)
        Lesson.objects.create(
            timetable=timetable,
            student_group=group_1,
            subject=subject,
            teacher=self.teacher,
            room=room_1,
            weekday="MON",
            start_time="09:00:00",
            end_time="10:00:00",
        )
        Lesson.objects.create(
            timetable=timetable,
            student_group=group_2,
            subject=subject,
            teacher=self.teacher,
            room=room_2,
            weekday="TUE",
            start_time="11:00:00",
            end_time="12:30:00",
        )
        self.authenticate(self.viewer)

        # When
        response = self.client.get(api_reverse("timetable-stats", args=[timetable.pk]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            {
                "id": timetable.pk,
                "name": "Autumn",
                "lessons_count": 2,
                "distinct_rooms_count": 2,
                "distinct_teachers_count": 1,
                "distinct_groups_count": 2,
                "total_student_seats": 30,
                "total_duration_minutes": 150,
                "average_group_size": 15.0,
                "average_room_capacity": 25.0,
            },
        )

    def test_given_planner_when_clearing_timetable_lessons_then_deletes_only_target_timetable_lessons(self):
        # Given
        data = self.make_lesson_data()
        other_timetable = Timetable.objects.create(name="Spring")
        self.authenticate(self.planner)
        self.client.post(api_reverse("lesson-list"), data, format="json")
        Lesson.objects.create(
            timetable=other_timetable,
            student_group=StudentGroup.objects.get(pk=data["student_group"]),
            subject=Subject.objects.get(pk=data["subject"]),
            teacher=self.teacher,
            room=Room.objects.get(pk=data["room"]),
            weekday="TUE",
            start_time="09:00:00",
            end_time="10:00:00",
        )

        # When
        response = self.client.post(api_reverse("timetable-clear-lessons", args=[data["timetable"]]))

        # Then
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["deleted_lessons_count"], 1)
        self.assertEqual(Lesson.objects.filter(timetable_id=data["timetable"]).count(), 0)
        self.assertEqual(Lesson.objects.filter(timetable=other_timetable).count(), 1)

    def test_given_authenticated_user_when_requesting_summary_and_docs_then_returns_aggregations_and_schema(self):
        # Given
        Room.objects.create(name="101", capacity=20)
        Room.objects.create(name="102", capacity=40)
        self.authenticate(self.viewer)

        # When
        summary_response = self.client.get(api_reverse("scheduling-summary"))
        docs_response = self.client.get("/api/docs/")
        schema_response = self.client.get("/api/schema/", HTTP_ACCEPT="application/json")

        # Then
        self.assertEqual(summary_response.status_code, status.HTTP_200_OK)
        self.assertEqual(summary_response.data["total_room_capacity"], 60)
        self.assertEqual(summary_response.data["average_room_capacity"], 30.0)
        self.assertEqual(docs_response.status_code, status.HTTP_200_OK)
        self.assertEqual(schema_response.status_code, status.HTTP_200_OK)
        schema = schema_response.json()
        self.assertIn("/api/lessons/{id}/reschedule/", schema["paths"])
        self.assertIn("/api/timetables/{id}/stats/", schema["paths"])
        self.assertIn("/api/timetables/{id}/clear-lessons/", schema["paths"])
        room_params = [param["name"] for param in schema["paths"]["/api/rooms/"]["get"]["parameters"]]
        self.assertIn("min_capacity", room_params)
        self.assertIn("max_capacity", room_params)


