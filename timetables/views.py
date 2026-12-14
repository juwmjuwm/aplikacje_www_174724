from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, Max, Min, Sum
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import acquire_user_write_lock
from accounts.serializers import UserSerializer
from timetable_planner.pagination import CollectionPagination
from .filters import LessonFilter, RoomFilter, StudentGroupFilter
from .models import (
    Lesson,
    Room,
    StudentGroup,
    Subject,
    Timetable,
    acquire_capacity_write_lock,
    ordered_lessons,
)
from .permissions import SchedulingPermission
from .serializers import (
    LessonListSerializer,
    LessonReadSerializer,
    LessonRescheduleSerializer,
    LessonWriteSerializer,
    RoomSerializer,
    SchedulingSummarySerializer,
    StudentGroupSerializer,
    SubjectSerializer,
    TimetableClearLessonsSerializer,
    TimetableLessonsSerializer,
    TimetableSerializer,
    TimetableStatsSerializer,
    find_lesson_conflicts,
    save_with_model_validation,
)


def get_optimized_lesson_queryset():
    return Lesson.objects.select_related(
        'timetable', 'student_group', 'subject', 'teacher', 'room'
    ).prefetch_related('teacher__groups')


class ProtectedDeleteMixin:
    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "Related lessons prevent deletion of this resource."},
                status=status.HTTP_409_CONFLICT,
            )


class TimetableViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = Timetable.objects.prefetch_related('lessons')
    serializer_class = TimetableSerializer
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ('name', 'description')
    ordering_fields = ('name', 'pk')

    @extend_schema(
        summary='List timetable lessons',
        description='Returns all lessons belonging to the timetable ordered by weekday and start time.',
        responses={
            200: TimetableLessonsSerializer,
            401: OpenApiResponse(description='Authentication required.'),
            404: OpenApiResponse(description='Timetable not found.'),
        },
    )
    @action(detail=True, methods=['get'])
    def lessons(self, request, pk=None):
        timetable = self.get_object()
        lessons = ordered_lessons(
            get_optimized_lesson_queryset().filter(timetable=timetable)
        )
        return Response({
            'id': timetable.pk,
            'name': timetable.name,
            'lessons': LessonReadSerializer(lessons, many=True).data,
        })

    @extend_schema(
        summary='Get timetable analytics',
        description='Computes ORM aggregations (Count, Sum, Avg) for lessons in the selected timetable.',
        responses={
            200: TimetableStatsSerializer,
            401: OpenApiResponse(description='Authentication required.'),
            404: OpenApiResponse(description='Timetable not found.'),
        },
    )
    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        timetable = self.get_object()
        metrics = timetable.lessons.aggregate(
            lessons_count=Count('id'),
            distinct_rooms_count=Count('room_id', distinct=True),
            distinct_teachers_count=Count('teacher_id', distinct=True),
            distinct_groups_count=Count('student_group_id', distinct=True),
            total_student_seats=Sum('student_group__size'),
            average_group_size=Avg('student_group__size'),
            average_room_capacity=Avg('room__capacity'),
        )
        total_duration_minutes = sum(
            (end_time.hour * 60 + end_time.minute) - (start_time.hour * 60 + start_time.minute)
            for start_time, end_time in timetable.lessons.values_list('start_time', 'end_time')
        )
        avg_group_size = metrics['average_group_size']
        avg_room_capacity = metrics['average_room_capacity']
        return Response({
            'id': timetable.pk,
            'name': timetable.name,
            'lessons_count': metrics['lessons_count'],
            'distinct_rooms_count': metrics['distinct_rooms_count'],
            'distinct_teachers_count': metrics['distinct_teachers_count'],
            'distinct_groups_count': metrics['distinct_groups_count'],
            'total_student_seats': metrics['total_student_seats'] or 0,
            'total_duration_minutes': total_duration_minutes,
            'average_group_size': round(avg_group_size, 2) if avg_group_size is not None else 0.0,
            'average_room_capacity': round(avg_room_capacity, 2) if avg_room_capacity is not None else 0.0,
        })

    @extend_schema(
        summary='Clear all timetable lessons',
        description='Atomically locks the timetable and its lessons before deleting all scheduled lessons.',
        request=None,
        responses={
            200: TimetableClearLessonsSerializer,
            401: OpenApiResponse(description='Authentication required.'),
            403: OpenApiResponse(description='PLANNER or ADMIN role required.'),
            404: OpenApiResponse(description='Timetable not found.'),
        },
    )
    @action(detail=True, methods=['post'], url_path='clear-lessons')
    def clear_lessons(self, request, pk=None):
        timetable = self.get_object()
        with transaction.atomic():
            locked_timetable = Timetable.objects.select_for_update().get(pk=timetable.pk)
            lesson_ids = list(
                Lesson.objects.select_for_update()
                .filter(timetable=locked_timetable)
                .values_list('pk', flat=True)
            )
            deleted_count, _ = Lesson.objects.filter(pk__in=lesson_ids).delete()
        return Response({
            'id': timetable.pk,
            'name': timetable.name,
            'deleted_lessons_count': deleted_count,
        })


class StudentGroupViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = StudentGroup.objects.all()
    serializer_class = StudentGroupSerializer
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = StudentGroupFilter
    search_fields = ('name',)
    ordering_fields = ('name', 'size', 'pk')


class SubjectViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = Subject.objects.all()
    serializer_class = SubjectSerializer
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ('name', 'description')
    ordering_fields = ('name', 'pk')


class RoomViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = Room.objects.all()
    serializer_class = RoomSerializer
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = RoomFilter
    search_fields = ('name',)
    ordering_fields = ('name', 'capacity', 'pk')


class TeacherViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = (
        get_user_model()
        .objects.filter(groups__name='TEACHER')
        .prefetch_related('groups')
        .distinct()
        .order_by('pk')
    )
    serializer_class = UserSerializer
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ('username', 'first_name', 'last_name')
    ordering_fields = ('username', 'first_name', 'last_name', 'pk')


@extend_schema_view(
    create=extend_schema(
        request=LessonWriteSerializer,
        responses={201: LessonReadSerializer},
    ),
    update=extend_schema(
        request=LessonWriteSerializer,
        responses={200: LessonReadSerializer},
    ),
    partial_update=extend_schema(
        request=LessonWriteSerializer,
        responses={200: LessonReadSerializer},
    ),
)
class LessonViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    permission_classes = [SchedulingPermission]
    pagination_class = CollectionPagination
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = LessonFilter
    search_fields = (
        'subject__name',
        'room__name',
        'student_group__name',
        'teacher__username',
        'teacher__first_name',
        'teacher__last_name',
    )
    ordering_fields = ('weekday', 'start_time', 'end_time', 'pk')

    def get_queryset(self):
        return ordered_lessons(get_optimized_lesson_queryset())

    def get_serializer_class(self):
        if self.action == 'list':
            return LessonListSerializer
        if self.action == 'retrieve':
            return LessonReadSerializer
        if self.action == 'reschedule':
            return LessonRescheduleSerializer
        return LessonWriteSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lesson = serializer.save()
        refetched = get_optimized_lesson_queryset().get(pk=lesson.pk)
        return Response(LessonReadSerializer(refetched).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        refetched = get_optimized_lesson_queryset().get(pk=updated.pk)
        return Response(LessonReadSerializer(refetched).data)

    @extend_schema(
        summary='Reschedule a lesson',
        description=(
            'Transactionally moves a lesson to a new weekday/time slot and optional room '
            'using row-level locks (select_for_update) to prevent concurrent booking conflicts.'
        ),
        request=LessonRescheduleSerializer,
        responses={
            200: LessonReadSerializer,
            400: OpenApiResponse(description='Invalid time interval or insufficient room capacity.'),
            401: OpenApiResponse(description='Authentication required.'),
            403: OpenApiResponse(description='PLANNER or ADMIN role required.'),
            404: OpenApiResponse(description='Lesson not found.'),
            409: OpenApiResponse(description='Room, teacher, or student group conflict at target time.'),
        },
    )
    @action(detail=True, methods=['post'], url_path='reschedule')
    def reschedule(self, request, pk=None):
        lesson_obj = self.get_object()
        serializer = LessonRescheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            lesson = Lesson.objects.select_for_update().select_related(
                'timetable', 'student_group', 'subject', 'teacher', 'room'
            ).get(pk=lesson_obj.pk)
            target_room_id = data['room'].pk if 'room' in data else lesson.room_id
            target_room = Room.objects.select_for_update().get(pk=target_room_id)
            student_group = StudentGroup.objects.select_for_update().get(pk=lesson.student_group_id)
            acquire_user_write_lock(lesson.teacher_id)
            acquire_capacity_write_lock(Room._meta.db_table, target_room.pk)
            acquire_capacity_write_lock(StudentGroup._meta.db_table, student_group.pk)

            if student_group.size > target_room.capacity:
                return Response(
                    {'room': ['Room capacity is smaller than the student group size.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            conflicts = find_lesson_conflicts(
                data['weekday'],
                data['start_time'],
                data['end_time'],
                target_room,
                lesson.teacher,
                student_group,
                exclude_pk=lesson.pk,
            )
            if conflicts:
                return Response(
                    {field: [message] for field, message in conflicts.items()},
                    status=status.HTTP_409_CONFLICT,
                )

            lesson.weekday = data['weekday']
            lesson.start_time = data['start_time']
            lesson.end_time = data['end_time']
            lesson.room = target_room
            save_with_model_validation(lesson.save)

        refetched = get_optimized_lesson_queryset().get(pk=lesson.pk)
        return Response(LessonReadSerializer(refetched).data, status=status.HTTP_200_OK)


class SchedulingSummaryAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary='Get global scheduling summary',
        description='Returns aggregated counts and room capacity statistics across the system.',
        responses={
            200: SchedulingSummarySerializer,
            401: OpenApiResponse(description='Authentication required.'),
        },
    )
    def get(self, request):
        room_stats = Room.objects.aggregate(
            rooms_count=Count('id'),
            total_room_capacity=Sum('capacity'),
            min_room_capacity=Min('capacity'),
            max_room_capacity=Max('capacity'),
            average_room_capacity=Avg('capacity'),
        )
        avg_capacity = room_stats['average_room_capacity']
        return Response({
            'timetables_count': Timetable.objects.aggregate(count=Count('id'))['count'],
            'lessons_count': Lesson.objects.aggregate(count=Count('id'))['count'],
            'student_groups_count': StudentGroup.objects.aggregate(count=Count('id'))['count'],
            'subjects_count': Subject.objects.aggregate(count=Count('id'))['count'],
            'rooms_count': room_stats['rooms_count'],
            'teachers_count': get_user_model().objects.filter(groups__name='TEACHER').aggregate(
                count=Count('id', distinct=True)
            )['count'],
            'total_room_capacity': room_stats['total_room_capacity'] or 0,
            'min_room_capacity': room_stats['min_room_capacity'] or 0,
            'max_room_capacity': room_stats['max_room_capacity'] or 0,
            'average_room_capacity': round(avg_capacity, 2) if avg_capacity is not None else 0.0,
        })


def unknown_api_route(request, path=""):
    return JsonResponse({"detail": "API endpoint not found."}, status=404)
