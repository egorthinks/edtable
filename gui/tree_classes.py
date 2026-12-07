import uuid
from typing import TypeVar

class Classroom():
    def __init__(self, number: str, subjects: list = [], timesheet: list = []) -> None:
        self.id: str = str(uuid.uuid4())
        self.number: str = number
        self.subjects: list = subjects
        self.timesheet: list = timesheet

    def display_name(self) -> str:
        return self.number

class Student():
    def __init__(self, first_name: str, second_name: str = "", 
                 third_name: str = "", subjects: list = []) -> None:
        self.id: str = str(uuid.uuid4())
        self.first_name: str = first_name
        self.second_name: str = second_name
        self.third_name: str = third_name
        self.subjects: list = subjects

    def display_name(self) -> str:
        return (self.second_name + self.first_name + self.third_name)

class Teacher():
    def __init__(self, first_name: str, second_name: str = "", 
                 third_name: str = "", subjects: list = [], timesheet: list = []):
        self.id: str = str(uuid.uuid4())
        self.first_name: str = first_name
        self.second_name: str = second_name
        self.third_name: str = third_name
        self.subjects: list = subjects
        self.timesheet: list = timesheet

    def display_name(self) -> str:
        return (self.second_name + self.first_name + self.third_name)

class Folder():
    def __init__(self, name: str) -> None:
        self.id: str = str(uuid.uuid4())
        self.name: str = name

    def display_name(self) -> str:
        return self.name

class Subject():
    def __init__(self, name: str) -> None:
        self.id: str = str(uuid.uuid4())
        self.name: str = name
        self.classrooms: list = []
        self.rules: list = [] 

    def display_name(self) -> str:
        return self.name  

class Subject_folder(Folder):
    pass