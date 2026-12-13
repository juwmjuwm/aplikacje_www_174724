import django_filters

from .models import Lesson, Room, StudentGroup


class LessonFilter(django_filters.FilterSet):
    """Range and relational filters for scheduled lessons."""

    start_time_from = django_filters.TimeFilter(field_name='start_time', lookup_expr='gte')
    start_time_to = django_filters.TimeFilter(field_name='start_time', lookup_expr='lte')
    end_time_from = django_filters.TimeFilter(field_name='end_time', lookup_expr='gte')
    end_time_to = django_filters.TimeFilter(field_name='end_time', lookup_expr='lte')
    min_room_capacity = django_filters.NumberFilter(field_name='room__capacity', lookup_expr='gte')
    max_room_capacity = django_filters.NumberFilter(field_name='room__capacity', lookup_expr='lte')
    min_group_size = django_filters.NumberFilter(field_name='student_group__size', lookup_expr='gte')
    max_group_size = django_filters.NumberFilter(field_name='student_group__size', lookup_expr='lte')

    class Meta:
        model = Lesson
        fields = ['timetable', 'student_group', 'subject', 'teacher', 'room', 'weekday']


class RoomFilter(django_filters.FilterSet):
    """Capacity range filters for rooms."""

    min_capacity = django_filters.NumberFilter(field_name='capacity', lookup_expr='gte')
    max_capacity = django_filters.NumberFilter(field_name='capacity', lookup_expr='lte')

    class Meta:
        model = Room
        fields = []


class StudentGroupFilter(django_filters.FilterSet):
    """Size range filters for student groups."""

    min_size = django_filters.NumberFilter(field_name='size', lookup_expr='gte')
    max_size = django_filters.NumberFilter(field_name='size', lookup_expr='lte')

    class Meta:
        model = StudentGroup
        fields = []
