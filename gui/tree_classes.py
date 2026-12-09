import uuid
from typing import TypeVar

class TreeObject():
    """Базовый объект хранящий id: str и tags: list"""
    def __init__(self) -> None:
        self.id: str = str(uuid.uuid4())
        self.tags: list = []

class Classroom(TreeObject):
    def __init__(self, number: str, subjects: list = [], timesheet: list = []) -> None:
        super().__init__()
        self.number: str = number
        self.subjects: list = subjects
        self.timesheet: list = timesheet

    def display_name(self) -> str:
        return self.number

class Student(TreeObject):
    def __init__(self, first_name: str, second_name: str = "", 
                 third_name: str = "", subjects: list = []) -> None:
        super().__init__()
        self.first_name: str = first_name
        self.second_name: str = second_name
        self.third_name: str = third_name
        self.subjects: list = subjects

    def display_name(self) -> str:
        return (self.second_name + self.first_name + self.third_name)

class Teacher(TreeObject):
    def __init__(self, first_name: str, second_name: str = "", 
                 third_name: str = "", subjects: list = [], timesheet: list = []):
        super().__init__()
        self.first_name: str = first_name
        self.second_name: str = second_name
        self.third_name: str = third_name
        self.subjects: list = subjects
        self.timesheet: list = timesheet

    def display_name(self) -> str:
        return (self.second_name + self.first_name + self.third_name)

class Folder(TreeObject):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name: str = name

    def display_name(self) -> str:
        return self.name

class Subject(TreeObject):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name: str = name
        self.classrooms: list = []
        self.rules: list = [] 

    def display_name(self) -> str:
        return self.name  

class StudentClass(TreeObject):
    def __init__(self, name: str):
        super().__init__()
        self.name: str = name
        self.student_list: list = []

    def display_name(self) -> str:
        return self.name


class Subject_folder(Folder):
    pass