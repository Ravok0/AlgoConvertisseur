from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from v2_backend.database import Base
from v2_backend.models import User, UserExample


def test_user_examples_are_owned_and_cascade_on_delete():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(email="student@example.test", role="user")
        session.add(user)
        session.flush()
        example = UserExample(user_id=user.id, title="Boucle", algorithm="Pour i de 1 à 5")
        session.add(example)
        session.commit()
        assert session.query(UserExample).filter_by(user_id=user.id).count() == 1
        session.delete(user)
        session.commit()
        assert session.query(UserExample).count() == 0
